"""Lee un repositorio ya descargado, sin correr nada de él, y dice qué tiene de sospechoso y qué no se pudo revisar.

Todo lo que hay ahí lo pudo escribir un atacante. No se sigue ningún enlace ni se abre nada de afuera, cada cosa tiene un
límite, y lo que no se revisó se dice: nunca es «limpio». Solo salen datos: un código, un lugar y un fragmento. El nivel y los
textos los pone findings.py, que toma esto también como el texto de un atacante. No usa nada propio de macOS, porque
también corre en Linux.

Los indicadores llegan en variables de entorno, desde src/lib/indicators.zsh. Sin ellos falla.

Uso: reader.py CARPETA   (un JSON por línea. La última es {"code": "end", "files": N}: sin ella, la lectura no terminó)
"""
import codecs
import contextlib
import json
import os
import re
import signal
import stat
import sys
import time
from collections import Counter, defaultdict, deque
from itertools import chain
from posixpath import dirname, join, normpath
from typing import DefaultDict, Dict, Iterable, Iterator, List, NamedTuple, Optional, Sequence, Set, Tuple
from unicodedata import normalize

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))  # con -I, Python no busca en la carpeta del programa

from autorun import (  # noqa: E402
    ENDS_OF_LINK, Alone, alone_in, called_in, files_run, has_file, has_plugins, is_in_sight, is_redirected, packages_in,
    TOOLS, Usual, role_of, scripts_run,
)
from commands import commands_in  # noqa: E402
from dependencies import CONFIGURATIONS, LOCKS, LockLimits, asked_in, locked_in, plain_lock, registries_in  # noqa: E402
from lockfiles import Problem  # noqa: E402
from domains import TooMuchWork, addresses_in, is_aside  # noqa: E402
from flow import Call, Has, Ran  # noqa: E402
from mentions import Indicators  # noqa: E402
from programs import HIDDEN_ADDRESS  # noqa: E402
from signs import UNDERSTOOD, Sign, as_kind, fragment, is_script, kind_of, signs_in, suffix_of  # noqa: E402

CODES = {
    "autorun_usual",
    "autorun_malicious", "autorun", "runs_download", "may_run_download", "script_download", "hidden_code", "spaced_code",
    "indicator", "indicator_text", "foreign_dependency", "obfuscated", "domain", "domain_aside",
    "compiled", "too_big", "not_text", "submodule", "lfs", "limit",  # lo que no se revisó
}
MAX_DEPTH = 100  # carpetas, una dentro de otra
SOURCES = LOCKS.union(CONFIGURATIONS)
MAX_OUTSIDE = 300_000  # las que se anotan de lo que corre en la Mac. Con más, cualquiera puede ser una de ellas
MAX_PATH = 1000  # letras de la ruta de una carpeta: una Mac no abre más de 1.024
MAX_NAME = 300  # letras del nombre de un paquete o de un submódulo
MAX_LINKS = 40  # enlaces que llevan a otro: ningún sistema sigue más
MAX_IN_FILE = 100  # dependencias o submódulos de un archivo
MAX_SAME = 2000  # veces que sale un código. Los dominios tienen su límite
MAX_PLACES = 20  # archivos en los que se dice un mismo dominio: el nombre ya se sabe
MAX_CALLED = 20_000  # veces que algo llama a los scripts de otro package.json
MAX_LFS = 1024  # bytes de lo que git deja en lugar de un archivo grande
GRACE = 60  # segundos después del límite: con un disco que no contesta, solo el sistema puede cortarlo


class Limits(NamedTuple):
    seconds: float = 300
    files: int = 60_000
    file_bytes: int = 2_000_000
    total_bytes: int = 1_000_000_000
    domains: int = 5_000
    lock: LockLimits = LockLimits()  # de una lista de paquetes: las de los proyectos grandes pasan de 2 MB


class Raw(NamedTuple):
    code: str
    path: str  # "" si es de todo el repositorio
    line: int  # 0 si es de todo el archivo
    snippet: str
    name: str  # el dominio, el indicador, el paquete o el submódulo. De «limit», cuál se alcanzó


# ---------- qué clase de archivo es ----------
NOT_CONTROL = bytes(one for one in range(256) if one in b"\t\n\v\f\r\x1b" or one >= 32 and one != 127)
CONTROL = re.compile("[\0-\x08\x0e-\x1a\x1c-\x1f\x7f\ufffd]")
COMPILED = re.compile(rb"\x7fELF|MZ|\0asm|!<arch>\n|dex\n|[\xce\xcf]\xfa\xed\xfe|\xfe\xed\xfa[\xce\xcf]|\xca\xfe\xba[\xbe\xbf]")
# Los que no son de un texto, aunque lo que siga lo sea: el sistema los corre igual
SURELY_COMPILED = re.compile(  # «MZ» son dos letras, y hace falta algo más
    rb"\x7fELF|\0asm|[\xce\xcf]\xfa\xed\xfe|\xfe\xed\xfa[\xce\xcf]|\xca\xfe\xba[\xbe\xbf]|MZ.{0,62}?[\0-\x08]", re.S)
# Lo que no tiene código que leer. Se pide también el nombre: «GIF89a=1» es el comienzo de un programa que sirve
MEDIA = re.compile(
    rb"\x89PNG|\xff\xd8\xff|GIF8|RIFF|BM|\x00\x00[\x01\x02]\x00|II\*\x00|MM\x00\*|icns|8BPS|wOF[F2]|OTTO|\x00\x01\x00\x00"
    rb"|true|ttcf|ID3|\xff[\xe0-\xff]|OggS|fLaC|\x1aE\xdf\xa3|%PDF|\x00\x00\x00\x01Bud1|.{4}ftyp|.{34}LP", re.S)
MEDIA_KINDS = set("png jpg jpeg gif webp avif heic bmp ico cur icns tif tiff psd woff woff2 ttf otf ttc eot mp3 mp4 m4a m4v "
                  "mov webm mkv ogg oga ogv opus wav flac aac avi pdf ds_store".split())
# Los de diseño, los documentos, los datos y las llaves, cada uno con su comienzo: un «.png» que por dentro es un «.zip» se dice
STARTS = {
    **dict.fromkeys("sketch docx xlsx pptx odt".split(), (b"PK\3\4",)), "fig": (b"fig-kiwi", b"PK\3\4"),
    "ai": (b"%PDF",), "apng": (b"\x89PNG",), **dict.fromkeys("db sqlite sqlite3".split(), (b"SQLite format 3\0",)),
    **dict.fromkeys("p12 pfx jks keystore".split(), (b"\xfe\xed\xfe\xed", b"0\x80", b"0\x81", b"0\x82", b"0\x83")),
}
PROGRAMS, BUILDS = UNDERSTOOD - {"html", "htm"}, {"makefile", "gnumakefile", "justfile", "rakefile"}
IN_CODE = re.compile(rf"\.(?:{'|'.join(sorted(STARTS))})(?![\w.-])", re.I)  # el nombre de uno, en una orden o en un programa
BEFORE_KIND = re.compile(r"[^\s\"'`/\\()\[\]{}<>|;&=,:$*]{1,200}\Z")
PATHS = re.compile(r"[^\s\"'`,;|&()<>=]{1,300}")  # las rutas y las palabras de una orden
IN_A_TEXT = re.compile(r"([\"'`])((?:(?!\1)[^\n]){1,300})\1")  # y las de un programa, que se escriben entre comillas
A_NAME = re.compile(r"(?=[.@+-]*\w)[\w.@+-]+")
LFS = re.compile(
    rb"version https://git-lfs\.github\.com/spec/v1\n(?:ext-[^\n]{1,200}\n){0,9}oid sha256:[0-9a-f]{64}\nsize \d{1,20}\n?")
SUBMODULE = re.compile(r"^[^\S\n]*\[\s{0,9}submodule\s{1,9}\"([^\"\n]{0,1000})\"", re.M)
ADDRESS_OF = re.compile(r"^[^\S\n]*url[^\S\n]*=", re.M)
IN_ENVIRONMENT = re.compile(r"^[^\S\n]*(?:export[^\S\n]+)?([A-Za-z_]\w*)[^\S\n]*=[^\S\n]*[\"']?(\S+)", re.M)
FAR_ADDRESS = re.compile(r"https?://(?!(?:localhost|127\.[\d.]+|0\.0\.0\.0|\[::1\])(?:[:/\"']|\Z))", re.I)


def _is_media(path: str, content: bytes) -> bool:
    kind = suffix_of(path)
    return kind in MEDIA_KINDS and bool(MEDIA.match(content)) or content.startswith(STARTS.get(kind, ()))


def _named_in(text: str) -> Iterator[str]:
    """Los documentos que nombra ese texto."""
    for found in IN_CODE.finditer(text):
        start = BEFORE_KIND.search(text, max(0, found.start() - 200), found.start())
        if start:
            yield _key(start[0] + found[0])


def _places_in(text: str, is_program: bool) -> Iterator[Tuple[str, str]]:
    """Las carpetas y los archivos que nombra lo que corre: ("a", "b.sh") de a/b.sh, ("", "b.sh") de $c/b.sh, y ("a", "") de
    a/*.sh y de «cd a»."""
    for token in PATHS.findall("\n".join(one[2] for one in IN_A_TEXT.finditer(text)) if is_program else text):
        *folders, last = map(_key, token.split("/"))
        before = folders[-1] if folders and A_NAME.fullmatch(folders[-1]) else ""
        if not A_NAME.fullmatch(last):
            yield before, ""
            continue
        yield before, last
        if not is_program or last[0] == ".":  # en un programa, «scripts» suelto puede ser cualquier cosa
            yield last, ""


def _text_of(content: bytes) -> Optional[str]:
    """El texto, con «\\n» al final de cada línea. None si no es un texto."""
    if content.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        text = content.decode("utf-16", "replace")
        strange = len(CONTROL.findall(text))
    else:
        text = content.decode("utf-8-sig", "replace")
        strange = len(content.translate(None, NOT_CONTROL))
    if strange * 50 > len(text):  # al azar son 1 de cada 9
        return None
    return text.replace("\r\n", "\n")


def _in_lines(text: str) -> str:
    """Con las demás letras que terminan una línea, como en domains.py. Para la Terminal son una letra más."""
    for end in ("\r", "\u2028", "\u2029"):
        text = text.replace(end, "\n")
    return text


def _key(path: str) -> str:
    """Es igual para dos rutas que son la misma en el disco de una Mac: no distingue mayúsculas ni cómo se escribe un acento."""
    return path.casefold() if path.isascii() else normalize("NFC", normalize("NFC", path).casefold())


def _name_of(path: str) -> str:
    return path.casefold().rpartition("/")[2]


def is_environment(path: str) -> bool:
    name = _name_of(path)
    return name.startswith(".env.") or name.endswith(".env")


# ---------- el recorrido ----------
OPEN_FOLDER = os.O_RDONLY | os.O_DIRECTORY


def _entries(fd: int) -> "Iterator[os.DirEntry[str]]":
    return os.scandir(fd)


class Tree:
    """Los archivos de una carpeta. Cada parte de una ruta se abre desde la carpeta que la tiene y sin seguir enlaces: así
    nada de adentro puede llevar afuera."""

    def __init__(self, folder: str, limits: Limits) -> None:
        self.limits = limits
        self.root = os.open(folder, OPEN_FOLDER)
        self.until = time.monotonic() + limits.seconds
        self.opened = ("", self.root)
        self.read_bytes = 0
        self.paths: List[str] = []
        self.links: Dict[str, Tuple[str, str]] = {}  # por su `_key`, la ruta que tiene y a dónde lleva
        self.others = 0  # carpetas y enlaces
        self.names: Dict[str, List[str]] = {}  # cada archivo, por su `_key`: así los busca el disco de una Mac

    def close(self) -> None:
        for fd in {self.root, self.opened[1]}:
            os.close(fd)

    def reached(self) -> str:
        """El límite que corta la lectura, si ya se alcanzó."""
        if time.monotonic() >= self.until:
            return "seconds"
        return "total" if self.read_bytes >= self.limits.total_bytes else ""

    def _open_folder(self, path: str) -> int:
        """La última queda abierta: casi siempre el archivo que sigue es de la misma."""
        if path != self.opened[0]:
            fd = os.dup(self.root)
            for part in path.split("/") if path else ():
                try:
                    inner = os.open(part, OPEN_FOLDER | os.O_NOFOLLOW, dir_fd=fd)
                finally:
                    os.close(fd)
                fd = inner
            if self.opened[1] != self.root:
                os.close(self.opened[1])
            self.opened = (path, fd)
        return self.opened[1]

    def look(self) -> Iterator[Raw]:
        """Anota los archivos, y dice lo que no se pudo mirar. Primero los de arriba: miles de carpetas no los dejan afuera."""
        waiting = deque([""])
        while waiting:
            folder = waiting.popleft()
            if self.reached():
                return
            files: List[str] = []
            is_full = False
            try:
                with contextlib.closing(_entries(self._open_folder(folder))) as entries:
                    folders: List[str] = []
                    for entry in entries:
                        path = join(folder, entry.name)
                        if entry.is_symlink():
                            self.links[_key(path)] = (path, os.readlink(entry.name, dir_fd=self.opened[1]))
                            self.others += 1
                        elif entry.is_dir(follow_symlinks=False):
                            if path != ".git":  # la de git no es del repositorio, y git no deja que uno traiga otra
                                folders.append(path)
                                self.others += 1
                        elif entry.is_file(follow_symlinks=False):
                            files.append(path)
                        is_full = len(self.paths) + len(files) > self.limits.files or self.others > self.limits.files
                        if is_full:
                            break
            except OSError:
                yield Raw("limit", folder, 0, "", "unreadable")
                continue
            for path in sorted(files)[:self.limits.files - len(self.paths)]:
                self.paths.append(path)
                self.names.setdefault(_key(path), []).append(path)
            if is_full:
                yield Raw("limit", "", 0, "", "files")
                return
            for path in sorted(folders):
                if path.count("/") >= MAX_DEPTH or len(path) > MAX_PATH:
                    yield Raw("limit", path, 0, "", "depth")
                else:
                    waiting.append(path)

    def content(self, path: str, limit: int) -> Tuple[bytes, bool]:
        """El comienzo de un archivo, y si eso es todo."""
        folder, _, name = path.rpartition("/")
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=self._open_folder(folder))
        with open(fd, "rb") as file:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise OSError("no es un archivo normal")
            content = file.read(limit + 1)
        self.read_bytes += len(content)
        return content[:limit], len(content) <= limit

    def find(self, path: str) -> Optional[Sequence[str]]:
        """Los archivos con esa ruta, también si pasa por un enlace. Nada se abre: None si sale del repositorio o da vueltas."""
        for _ in range(MAX_LINKS):
            if path.startswith(("/", "..")):
                return None
            found = self.names.get(_key(path))
            if found or not self.links or path.count("/") > MAX_DEPTH:
                return found or ()
            parts = path.split("/")
            starts = ("/".join(parts[:size]) for size in range(1, len(parts) + 1))
            link = next((one for one in starts if _key(one) in self.links), None)
            if link is None:
                return ()
            path = normpath(join(dirname(link), self.links[_key(link)][1], path[len(link) + 1:]))
        return None


# ---------- los dominios ----------
class Domains:
    """Los dominios de todo el repositorio, con un límite. Los que cuentan salen en cuanto aparecen; los demás esperan al
    final, y usan el lugar que quede."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.counted: "Counter[str]" = Counter()
        self.aside: Dict[str, List[Raw]] = {}
        self.is_full = False

    def of(self, text: str, path: str, runs_alone: bool, shown: str) -> Iterator[Raw]:
        """Los de un archivo, una vez cada uno: el primero que cuenta o, si no hay, el primero. `shown` es su nombre, o el que
        dice qué es. Puede terminar con `TooMuchWork`: los que encontró hasta ahí ya salieron."""
        is_package = _name_of(path) == "package.json"
        # De un package.json corren sus scripts: la página del proyecto sigue sin contar
        shown = "package.json" if is_package and runs_alone else shown
        counted: Dict[str, int] = {}
        others: Dict[str, int] = {}
        is_too_much = False
        try:
            for place in addresses_in(text, shown):
                into = counted if place.counts or runs_alone and not is_package else others
                if len(into) < self.limit:
                    into.setdefault(place.name, place.line)
                elif place.name not in into:
                    self.is_full = True
        except TooMuchWork:
            is_too_much = True
        for raw in self._raws("domain", text, path, counted):
            if raw.name in self.aside:  # si el archivo ya se había leído de otra forma
                self.aside[raw.name] = [one for one in self.aside[raw.name] if one.path != path]
            if raw.name in self.counted or len(self.counted) < self.limit:
                self.counted[raw.name] += 1
                if self.counted[raw.name] <= MAX_PLACES:
                    yield raw
            else:
                self.is_full = True
        for raw in self._raws("domain_aside", text, path, {name: line for name, line in others.items() if name not in counted}):
            if raw.name in self.aside or len(self.aside) < self.limit:
                places = self.aside.setdefault(raw.name, [])
                places += [raw] if len(places) < MAX_PLACES and raw not in places else []
            elif raw.name not in self.counted:
                self.is_full = True
        if is_too_much:
            raise TooMuchWork

    @staticmethod
    def _raws(code: str, text: str, path: str, lines: Dict[str, int]) -> Iterator[Raw]:
        start, number = 0, 1
        for name, line in lines.items():  # están en orden
            while number < line:
                start = text.find("\n", start) + 1
                number += 1
            end = text.find("\n", start)
            start = max(start, text.find(name, start, end if end >= 0 else len(text)))
            yield Raw(code, path, line, fragment(text, start), name)

    def rest(self) -> Iterator[Raw]:
        room = self.limit - len(self.counted)
        for name, places in self.aside.items():
            if name not in self.counted:
                room -= 1
                if room < 0:
                    self.is_full = True
                    continue
            yield from places
        if self.is_full:
            yield Raw("limit", "", 0, "", "domains")


# ---------- la lectura ----------
CODE = {"autorun_malicious", "runs_download", "may_run_download", "script_download", "hidden_code", "spaced_code",
        "obfuscated"}


class How(NamedTuple):
    """Cómo se lee el código de un archivo."""
    runs_alone: bool
    kinds: Sequence[str]  # con el nombre de cada lenguaje. Vacío es con el suyo
    commands: Optional[str]  # lo que corre solo, si no es todo el archivo


LIST = "list"  # el papel de un enlace a un archivo que dice de dónde vienen las dependencias


class Reader:
    def __init__(self, folder: str, limits: Limits) -> None:
        self.indicators = Indicators()
        self.tree = Tree(folder, limits)
        self.domains = Domains(limits.domains)
        self.files = 0  # los que se leyeron
        self.roles: Dict[str, Dict[str, str]] = {}  # de cada archivo que corre algo solo, con qué nombre y qué es
        self.run: Set[str] = set()  # los archivos que corre algo de eso
        self.waiting: List[str] = []  # los mismos, en orden
        # Lo que corre un contenedor se sigue después de lo que corre en la Mac: si los dos corren un archivo, corre en la Mac
        self.is_inside = False
        self.inside: Set[str] = set()  # los que solo corren ahí
        self.later: List[Tuple[str, Alone]] = []
        self.done: Set[str] = set()
        self.asking: Optional[Tuple[str, Has]] = None
        # Con qué se corre cada uno, si su nombre no lo dice. Y lo que se supo de uno que ya se había leído
        self.kinds: DefaultDict[str, List[str]] = defaultdict(list)
        self.late: List[Tuple[str, str]] = []
        self.added: Set[Raw] = set()  # lo que ya salió por eso
        self.environment: Set[str] = set()  # las variables de los .env. Con «//», las que solo pueden ser un servidor
        self.packages: DefaultDict[str, List[str]] = defaultdict(list)  # cada package.json, por su nombre o el de su carpeta
        self.calls: Dict[Tuple[str, Call], None] = {}  # desde qué archivo se llama a los scripts de otro package.json
        self.new: List[Tuple[str, Call]] = []  # las que faltan seguir
        self.called: DefaultDict[str, Set[str]] = defaultdict(set)  # los scripts de cada package.json que se miraron por eso
        self.count = 0  # las veces que se siguió una
        self.documents: List[str] = []  # los que no son un texto, y es normal
        # Los que nombra una orden o un programa: esos los abre alguien. Una imagen se nombra en todas partes: cuenta si corre
        self.named: Set[str] = set()
        self.has_container = False
        self.outside: Set[Tuple[str, str]] = set()  # las carpetas y los archivos que nombra lo que corre en la Mac
        self.outside_count = 0  # cuentan también las repeticiones, aunque no ocupen otro lugar en el conjunto
        self.unfinished: Dict[str, None] = {}  # los que no se terminaron de mirar, y falta decirlo
        self.said: Set[str] = set()
        self.basenames: Set[str] = set()
        self.mentioned: Set[str] = set()  # nombres de archivo que algo del repositorio abre o nombra
        self.usual = Usual()

    def read(self) -> Iterator[Raw]:
        """Lo que tiene el repositorio. Un código que sale miles de veces ya no dice nada nuevo, y lo que falta se dice."""
        given: "Counter[str]" = Counter()
        pending: List[Raw] = []
        binaries: List[Raw] = []
        doubtful: Set[str] = set()
        with contextlib.closing(self.tree):
            for raw in self._all():
                if raw.code in ("not_text", "compiled") and raw.name == "":
                    binaries.append(raw)
                    continue
                if raw.code == "autorun" and role_of(raw.path) in ("package", "hook") and len(pending) < MAX_SAME:
                    pending.append(raw)
                    continue
                if raw.code not in ("domain", "domain_aside", "autorun"):
                    doubtful.add(raw.path)
                    if raw.code == "foreign_dependency" and raw.name.casefold() in TOOLS:
                        self.usual.blocked.add(raw.name.casefold())
                    if (raw.code == "limit"
                            or _name_of(raw.path) in SOURCES or _name_of(raw.path) == "tsconfig.json"
                            or role_of(raw.path) == "package" and raw.code in ("too_big", "not_text", "compiled", "lfs")):
                        self.usual.complete = False
                given[raw.code] += 1
                if raw.code.startswith("domain") or given[raw.code] <= MAX_SAME:
                    yield raw._replace(name=raw.name[:MAX_NAME])
            for raw in pending:
                if raw.path not in doubtful and self.usual.allows(raw.path, raw.line):
                    raw = raw._replace(code="autorun_usual")
                given[raw.code] += 1
                if given[raw.code] <= MAX_SAME:
                    yield raw
            for raw in binaries:
                if not self._referenced(raw.path):
                    raw = raw._replace(name="unreferenced")
                given[raw.code] += 1
                if given[raw.code] <= MAX_SAME:
                    yield raw
        if any(count > MAX_SAME and not code.startswith("domain") for code, count in given.items()):
            yield Raw("limit", "", 0, "", "results")

    @contextlib.contextmanager
    def _part(self, path: str) -> Iterator[None]:
        """Una parte de la lectura de un archivo. Si es demasiado, o falla con un texto que nadie pensó, se pierde solo esa
        parte, y se dice: nada de lo que tenga un archivo puede terminar la lectura de los demás."""
        try:
            yield
        except Exception:  # Control-C y el fin del programa no lo son
            self.unfinished[path] = None

    def _has(self, path: str) -> Has:
        """Con el mismo para todo un archivo, `commands_in` no lo lee dos veces."""
        if not self.asking or self.asking[0] != path:
            self.asking = path, has_file(path, self.tree.find)
        return self.asking[1]

    def _say_unfinished(self) -> Iterator[Raw]:
        yield from (Raw("limit", path, 0, "", "work") for path in self.unfinished if path not in self.said)
        self.said.update(self.unfinished)
        self.unfinished.clear()

    def _all(self) -> Iterator[Raw]:
        with self._part(""):
            yield from self.tree.look()
        self.basenames = {_key(_name_of(path)) for path in self.tree.paths if suffix_of(path) not in MEDIA_KINDS}
        self.basenames.update(_key(_name_of(path)) for path, _ in self.tree.links.values()
                              if suffix_of(path) not in MEDIA_KINDS)
        for path in self.tree.paths:
            self.usual.path(path)
        for path, _ in self.tree.links.values():
            self.usual.path(path)
            if role_of(path) or _name_of(path) in SOURCES or _name_of(path) in (".husky", "_", "tsconfig.json"):
                self.usual.complete = False
        yield from self._find_roles()
        for group in self._groups():
            yield from self._more() if group is self.waiting else self._follow()
            for path in group:
                if self.tree.reached():
                    break
                if path in self.done:
                    continue
                self.done.add(path)
                with self._part(path):
                    yield from self._read_file(path)
                yield from self._say_unfinished()
                if group is self.waiting:
                    yield from self._more()
        yield from self._more()
        yield from (Raw("not_text", path, 0, "", "") for path in self.documents if self._referenced(path) or (
            suffix_of(path) in STARTS and _key(_name_of(path)) in self.named))
        if self.tree.reached():  # también si el último archivo fue el que lo alcanzó
            yield Raw("limit", "", 0, "", self.tree.reached())
        yield from self.domains.rest()

    def _groups(self) -> Iterator[List[str]]:
        """Lo que corre solo va primero, y después lo que ayuda a entender el resto. `self.waiting` crece mientras se
        recorre."""
        yield [one for one in self.roles if one not in self.run]
        yield list(filter(is_environment, self.tree.paths))
        yield self.waiting
        self.is_inside = True
        for shown, alone in self.later:
            self._call(shown, alone.calls_inside)
            with self._part(shown):
                self._run_all(files_run(alone.inside, shown, self.tree.find), True)
        yield self.waiting
        yield self.tree.paths

    def _more(self) -> Iterator[Raw]:
        """Lo que falta de lo que ya se leyó: los scripts que llama, y los archivos que también se corren con otro lenguaje."""
        yield from self._follow()
        while self.late and not self.tree.reached():
            path, kind = self.late.pop()
            with self._part(path):
                yield from self._read_late(path, kind)
            yield from self._say_unfinished()
            yield from self._follow()

    def _find_roles(self) -> Iterator[Raw]:
        for path in self.tree.paths:
            with self._part(path):
                self._is(role_of(path), path, path)
        for link, _ in self.tree.links.values():  # el editor y los gestores los siguen
            with self._part(link):
                yield from self._find_linked(link)
        yield from self._say_unfinished()

    def _find_linked(self, link: str) -> Iterator[Raw]:
        if has_plugins(link):  # no se busca qué hay en la otra carpeta
            yield Raw("limit", link, 0, "", "link")
        for end in ENDS_OF_LINK:
            role = role_of(link + end)
            role = LIST if not role and not end and _name_of(link) in (*LOCKS, *CONFIGURATIONS) else role
            if role is None:
                continue
            found = self.tree.find(link + end)
            for path in found or ():
                self._is(role, path, link + end)
            if found is None or not found and not end:  # no se sabe qué corre
                yield Raw("limit", link, 0, "", "link")

    def _is(self, role: Optional[str], path: str, shown: str) -> None:
        if role:
            self.roles.setdefault(path, {})[shown] = role
            self.has_container = self.has_container or role == "container"
        if role in ("plugin", "gyp"):  # se leen con los demás programas, cuando ya se sabe qué hay en los .env
            self._runs(path)

    def _call(self, shown: str, calls: Iterable[Call]) -> None:
        for call in calls:
            if (shown, call) not in self.calls:
                self.calls[(shown, call)] = None
                self.new.append((shown, call))

    def _follow(self) -> Iterator[Raw]:
        """Los scripts de otro package.json que corre lo que ya se leyó: npm --prefix tools run a."""
        while self.new and self.count <= MAX_CALLED:
            together: DefaultDict[Tuple[str, str], List[str]] = defaultdict(list)
            for shown, call in self.new:
                together[("", call.package) if call.package else (shown, call.folder)] += call.words
            self.new = []
            wanted: DefaultDict[str, List[List[str]]] = defaultdict(list)
            for (shown, place), words in together.items():
                with self._part(shown):
                    for path in packages_in(place, shown, self.tree.find) if shown else self._packages_named(place):
                        self.count += 1
                        if self.count > MAX_CALLED:
                            yield Raw("limit", "", 0, "", "work")
                            return
                        wanted[path].append(words)
            for path, lists in wanted.items():
                if self.tree.reached():
                    return
                with self._part(path):
                    yield from self._read_called(path, chain.from_iterable(lists))
            yield from self._say_unfinished()

    def _packages_named(self, package: str) -> Iterable[str]:
        """Los del repositorio que se llaman así, o que están en una carpeta con ese nombre."""
        if package == "/":
            return self.tree.find("package.json") or ()
        if any(one in package for one in "*{[!"):  # pnpm --filter './a/**'
            return [path for path, roles in self.roles.items() if "package" in roles.values()]
        return self.packages.get(_key(package.strip("./^").rpartition("/")[2]), ())

    def _read_called(self, path: str, words: Iterable[str]) -> Iterator[Raw]:
        """Lo que ya se dijo de ese archivo no cambia: solo se agrega lo que corre."""
        try:
            content, _ = self.tree.content(path, self.tree.limits.file_bytes)
        except OSError:
            return  # ya se dijo
        text = _in_lines(_text_of(content) or content.decode("utf-8", "replace"))
        alone = called_in(text, words, self.called[path], self._has(path), self.is_inside)
        yield from (Raw(one.code, path, *one[1:]) for one in alone.signs)
        self._call(path, alone.calls)
        if not self.is_inside:
            self._names(alone.commands or "", False)
            self._mention(alone.commands or "", False)
        with self._part(path):
            self._run_all(files_run(alone.words, path, self.tree.find), True)
        yield from (Raw(one.code, path, *one[1:]) for one in self.indicators.signs_in(text, path, True, alone.commands)
                    if one.code == "indicator")

    def _find_gyp(self, folder: str) -> Iterator[Raw]:
        shown = join(folder, "binding.gyp")
        found = self.tree.find(shown)
        for path in found or ():
            self._is("gyp", path, shown)
        if found is None:
            yield Raw("limit", shown, 0, "", "link")

    def _runs(self, path: str) -> None:
        if path not in self.run:
            self.run.add(path)
            self.waiting.append(path)
            if self.is_inside:
                self.inside.add(path)

    def _read_file(self, path: str) -> Iterator[Raw]:
        shown = {path: None, **self.roles.get(path, {})}  # también con el nombre de cada enlace
        is_program = path in self.run or any(role != LIST for role in self.roles.get(path, {}).values())
        # Las reglas de un programa pueden tardar 40 segundos con 10 MB
        is_lock = not is_program and not LOCKS.isdisjoint(map(_name_of, shown))
        try:
            content, is_whole = self.tree.content(path, self.tree.limits.lock.size if is_lock else self.tree.limits.file_bytes)
        except OSError:
            yield Raw("limit", path, 0, "", "unreadable")
            return
        self.files += 1
        if _name_of(path) in LOCKS and not is_program and b"\0" not in content:  # bun.lockb es binario
            content = plain_lock(_name_of(path), content)
        # Todo el archivo: la Terminal se queja de una línea así, y sigue con las demás
        if len(content) <= MAX_LFS and LFS.fullmatch(content):
            yield Raw("lfs", path, 0, "", "")
            return
        text = _text_of(content)
        if text is not None and SURELY_COMPILED.match(content):
            yield Raw("compiled", path, 0, "", "")
        may_run = path in self.roles or path in self.run
        if text is None:
            is_compiled = bool(COMPILED.match(content))
            if is_compiled or may_run or not _is_media(path, content):
                yield Raw("compiled" if is_compiled else "not_text", path, 0, "", "")
            else:
                self.documents.append(path)
            if is_compiled or not may_run:
                return
            text = content.decode("utf-8", "replace")  # Node corre un archivo aunque tenga letras que no son de un texto
        elif not is_whole:
            yield Raw("too_big", path, 0, "", "")
        with self._part(path):
            yield from self._read_text(path, text)
        if is_whole and (role_of(path) in ("package", "hook") or _name_of(path) == "tsconfig.json"):
            try:
                self.usual.note(path, content.decode("utf-8"))
            except Exception:
                self.usual.complete = False
        text = ""  # el documento de una lista grande ocupa mucho más
        for one in shown if is_whole else ():
            if not self.tree.reached():
                with self._part(one):
                    yield from self._dependencies(one, content)

    def _read_late(self, path: str, kind: str) -> Iterator[Raw]:
        """Lo que se agrega si un archivo que ya se leyó también se corre con ese lenguaje."""
        try:
            content, _ = self.tree.content(path, self.tree.limits.file_bytes)
        except OSError:
            return  # ya se dijo
        text = _text_of(content) or content.decode("utf-8", "replace")
        plain, runs_alone = _in_lines(text), path in self.run
        how = How(runs_alone, [kind], None if runs_alone else "")
        known: Set[Sign] = set()
        with contextlib.suppress(TooMuchWork):  # ya se dijo
            known.update(self.indicators.signs_in(plain, path, runs_alone, how.commands))
            known.update(signs_in(plain, path, runs_alone, False, self.environment))
        with_domains = is_aside(path) and not runs_alone
        for raw in self._read_code(path, text, how):
            is_new = with_domains if raw.code == "domain" else (
                raw.code != "indicator_text" and Sign(raw.code, *raw[2:]) not in known)
            if is_new and raw not in self.added:
                self.added.add(raw)
                yield raw

    def _read_text(self, path: str, text: str) -> Iterator[Raw]:
        malicious: Set[int] = set()  # las líneas donde ya se dijo
        runs_alone = path in self.run
        commands: Optional[str] = None if runs_alone else ""  # lo que corre solo, si no es todo el archivo
        for shown, role in self.roles.get(path, {}).items():
            if role == LIST:
                continue
            if self.tree.reached():  # puede tener miles de nombres, uno por cada enlace
                break
            with self._part(shown):
                body = text if role in ("envrc", "hook") else _in_lines(text)
                alone = alone_in(role, body, shown, self.environment, self._has(shown))
                runs_alone = runs_alone or any(one.code.startswith("autorun") for one in alone.signs)
                if alone.signs:
                    outside = alone.commands if alone.outside is None else alone.outside
                    self._names(body if outside is None else outside, False)
                    self._mention(body if outside is None else outside, False)
                    commands = None if commands is None or alone.commands is None else f"{commands}\n{alone.commands}"
                malicious.update(one.line for one in alone.signs if one.code == "autorun_malicious")
                yield from (Raw(one.code, shown, *one[1:]) for one in alone.signs)
                if not alone.is_understood:
                    yield Raw("limit", shown, 0, "", "config")
                if not alone.is_whole:
                    self.unfinished[shown] = None
                self._call(shown, alone.calls)
                self.later.append((shown, alone))
                self.named.update(_named_in(alone.scripts))
                self._mention(alone.scripts, False)
                if role == "package":
                    for name in {_key(dirname(path).rpartition("/")[2]),
                                 _key(alone.name.rpartition("/")[2][:MAX_NAME])} - {""}:
                        self.packages[name].append(path)
                if alone.with_gyp:
                    yield from self._find_gyp(dirname(shown))
                self._run_all(files_run(alone.words, shown, self.tree.find), True)
                self._run_all(files_run(alone.asked, shown, self.tree.find), False)
        if is_environment(path):
            for name, value in IN_ENVIRONMENT.findall(_in_lines(text)):
                is_address = FAR_ADDRESS.match(value) or HIDDEN_ADDRESS.match(value)
                if is_address or FAR_ADDRESS.match("http://" + value):
                    self.environment.add(name if is_address else "//" + name)
        for raw in self._read_code(path, text, How(runs_alone, ["", *self.kinds.get(path, ())], commands)):
            if raw.code not in CODE or raw.line not in malicious and not (
                    malicious and raw.code in ("runs_download", "autorun_malicious")):
                yield raw
        if path == ".gitmodules":
            with self._part(path):
                yield from self._some(path, self._submodules(_in_lines(text)))

    def _read_code(self, path: str, text: str, how: How) -> Iterator[Raw]:
        """Lo que hay en un archivo si se lee como un programa de cada uno de esos lenguajes."""
        plain, has = _in_lines(text), self._has(path)
        seen: Set[Sign] = set()
        for kind in how.kinds:
            shown = as_kind(path, kind)
            asked: Dict[Ran, None] = {}
            is_shell = is_script(text, shown, how.runs_alone)
            body = text if is_shell else plain
            if is_shell or suffix_of(shown) in PROGRAMS or _name_of(shown).lower() in BUILDS:
                self.named.update(_named_in(body))
                self._mention(body, not is_shell)
            if path in self.inside and is_redirected(body):  # lo que llame ya no baja de donde dice
                self.is_inside = False
            if path in self.run and path not in self.inside:
                self._names(body, not is_shell)
                self._mention(body, not is_shell)
            if path in self.run:
                with self._part(path):
                    self._run_all(scripts_run(body, shown, is_shell, has, self.tree.find), True)
                with self._part(path):
                    self._call(path, commands_in(body, shown, has).calls if is_shell else ())
            with self._part(path):
                for one in signs_in(body, shown, how.runs_alone, is_shell, self.environment, asked, has):
                    if one.code == "spaced_code" and plain != text:  # con otro final de línea, lo que sigue tampoco se ve
                        one = one._replace(code="hidden_code")
                    is_danger = one.code == "autorun_malicious"
                    if is_danger and self._runs_only_inside(path) and is_in_sight(commands_in(body, shown, has)):
                        one = one._replace(code="script_download")
                    if one not in seen:
                        seen.add(one)
                        yield Raw(one.code, path, *one[1:])
            with self._part(path):
                self._run_all(files_run(asked, path, self.tree.find), path in self.run)
        with self._part(path):
            yield from (Raw(one.code, path, *one[1:]) for one in self.indicators.signs_in(
                plain, shown, how.runs_alone, how.commands))
        with self._part(path):
            yield from self.domains.of(plain, path, how.runs_alone, shown)

    def _names(self, text: str, is_program: bool) -> None:
        """Anota lo que nombra algo que corre en la Mac. Solo importa si hay un contenedor."""
        if self.has_container and self.outside_count < MAX_OUTSIDE:
            for place in _places_in(text, is_program):
                self.outside.add(place)
                self.outside_count += 1
                if self.outside_count >= MAX_OUTSIDE:
                    break

    def _mention(self, text: str, is_program: bool) -> None:
        """Anota los archivos del repositorio que ese texto abre, nombra o arma con variables."""
        if not self.basenames or len(self.mentioned) >= MAX_OUTSIDE:
            return
        for _, last in _places_in(text, is_program):
            key = _key(last)
            if key in self.basenames:
                self.mentioned.add(key)
                if len(self.mentioned) >= MAX_OUTSIDE:
                    return

    def _referenced(self, path: str) -> bool:
        """Si algo del repositorio corre, abre o nombra ese archivo."""
        if path in self.run or path in self.roles or path in self.kinds:
            return True
        return _key(_name_of(path)) in self.named or _key(_name_of(path)) in self.mentioned

    def _runs_only_inside(self, path: str) -> bool:
        """Si lo corre un contenedor, y nada de lo que corre en la Mac nombra ese archivo ni su carpeta."""
        folder, name = map(_key, (dirname(path).rpartition("/")[2], _name_of(path)))
        named = {("", name), (folder, name), (folder or name, "")}
        return path in self.inside and self.outside_count < MAX_OUTSIDE and self.outside.isdisjoint(named)

    def _run_all(self, paths: Iterable[Tuple[str, str]], runs_alone: bool) -> None:
        """Anota los archivos que se corren, y con qué. Puede terminar con `TooMuchWork`, si eran demasiados para mirarlos
        todos."""
        for path, language in paths:
            kind = kind_of(path, language)
            if kind and kind not in self.kinds[path]:
                self.kinds[path].append(kind)
                if path in self.done:
                    self.late.append((path, kind))
            if runs_alone:
                self._runs(path)

    def _dependencies(self, path: str, content: bytes) -> Iterator[Raw]:
        name = _name_of(path)
        try:
            if name in LOCKS:
                yield from self._some(path, locked_in(name, content, self.tree.limits.lock))
            elif name == "package.json" or name in CONFIGURATIONS:
                text = _in_lines(_text_of(content) or content.decode("utf-8", "replace"))
                yield from self._some(path, asked_in(text) if name == "package.json" else registries_in(name, content, text))
        except Problem:
            yield Raw("limit", path, 0, "", "lockfile" if name in LOCKS else "config")

    @staticmethod
    def _submodules(text: str) -> Iterator[Sign]:
        for found in SUBMODULE.finditer(text):
            end = text.find("\n[", found.end())
            url = ADDRESS_OF.search(text, found.end(), end if end >= 0 else len(text))
            shown = fragment(text, url.end() if url else found.start())
            yield Sign("submodule", text.count("\n", 0, found.start()) + 1, shown, found[1])

    @staticmethod
    def _some(path: str, signs: Iterable[Sign]) -> Iterator[Raw]:
        for number, one in enumerate(signs):
            if number == MAX_IN_FILE:
                yield Raw("limit", path, 0, "", "results")
                return
            yield Raw(one.code, path, *one[1:])


def read_tree(folder: str, limits: Limits) -> Iterator[Raw]:
    """KeyError si falta un indicador, y OSError si la carpeta no se puede abrir: antes de dar nada."""
    return Reader(folder, limits).read()


# ---------- la salida ----------
SURROGATE = re.compile("[\ud800-\udfff]")


def _writable(value: object) -> object:
    """Sin las letras que no se pueden escribir en UTF-8. Un byte de un nombre que no es UTF-8 queda como «\\xff»."""
    return SURROGATE.sub(lambda one: f"\\x{ord(one[0]) - 0xdc00:02x}" if "\udc80" <= one[0] <= "\udcff" else "\ufffd", value) \
        if isinstance(value, str) else value


def as_line(raw: Raw) -> bytes:
    """Un JSON en ASCII: ninguna letra de un nombre puede cortar la línea ni llegar a la Terminal."""
    return json.dumps({key: _writable(value) for key, value in raw._asdict().items()}).encode() + b"\n"


def main(folder: str) -> None:
    limits = Limits()
    signal.alarm(int(limits.seconds) + GRACE)
    try:
        reader = Reader(folder, limits)
    except KeyError as missing:
        sys.exit(f"No se leyó nada: faltan los indicadores de {missing.args[0]}.")
    except OSError as error:
        sys.exit(f"No se pudo abrir la carpeta: {error.strerror}.")
    for raw in reader.read():
        sys.stdout.buffer.write(as_line(raw))
        sys.stdout.buffer.flush()  # de una vez: si no termina, esto no se pierde
    sys.stdout.buffer.write(json.dumps({"code": "end", "files": reader.files}).encode() + b"\n")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Uso: reader.py CARPETA")
    main(sys.argv[1])
