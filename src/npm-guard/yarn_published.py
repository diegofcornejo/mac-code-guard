"""Lo que publica el registro público de un paquete, y si una carpeta de node_modules es eso, archivo por archivo.

El .tgz lo pudo hacer un atacante. Se abre en una carpeta privada, y solo con archivos y carpetas.
"""
import contextlib
import gzip
import io
import itertools
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import unicodedata
import zlib
from typing import BinaryIO, Callable, Collection, Dict, Iterator, Optional, Set
from urllib.parse import quote

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "lib")]

from answers import Question, answer_of  # noqa: E402
from lockfiles import NAME, VERSION  # noqa: E402
from project import sha512  # noqa: E402
from yarn_installed import IS_LINK, MODULES, Unchecked, shown  # noqa: E402

REGISTRY = "https://registry.npmjs.org/"
MARK = ".npm-guard-hecho"
FINDER = ".DS_Store"  # lo deja Finder en cada carpeta que se abre: no es del paquete
LEFT_OUT = {".bin", ".yarn-metadata.json", ".yarn-tarball.tgz"}  # nada que se llame así lo copia yarn, a ninguna altura

MAX_SIZE = 200_000_000  # de un paquete, ya abierto
MAX_FILES = 20_000
MAX_HEADER = 16_384  # lo que ocupa, además del contenido, lo que un .tgz dice de un archivo. Uno de verdad no llega a 2 KB
HEAVY = 20_000_000  # los más grandes se descargan de a uno, para no tenerlos juntos en la memoria

# Para find: quita el bloqueo de lo que lo tenga, y abre las carpetas cerradas
OPEN_ALL = ("(", "-flags", "+uchg,uappnd", "-exec", "/usr/bin/chflags", "-h", "nouchg,nouappnd", "{}", ";", "-false", ")", "-o",
            "-type", "d", "!", "-perm", "-700", "-exec", "/bin/chmod", "u+rwx", "{}", ";")

ODD_ANSWER = "el registro público contestó algo que no se entiende"
TOO_BIG = "lo que publica el registro ocupa demasiado"
NOT_OPENED = "no se puede abrir lo que publica el registro"
NO_COPY = "no se pudo hacer una copia para correrlo"

Get = Callable[[str], bytes]
Check = Callable[[], None]  # falla si hay que parar


class NotPublished(Exception):
    """La lanza quien descarga, si el registro contesta que no tiene eso."""


class Differs(Unchecked):
    """Un archivo no es el que publica el registro."""

    def __init__(self, why: str, path: str) -> None:
        super().__init__(f"{why}: {shown(path)}")


class Missing(Differs):
    pass


def say(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


# --- Si una carpeta es lo que se publicó ---


def _files(folder: str, check: Check, skips: Callable[[str], bool] = lambda path: False) -> Dict[str, int]:
    """Cada archivo, y su tamaño. Falla si hay algo que no es un archivo ni una carpeta."""
    found: Dict[str, int] = {}
    waiting, steps = [""], itertools.count(1)
    while waiting:
        at = waiting.pop()
        try:
            with os.scandir(os.path.join(folder, at)) as entries:
                for entry in entries:
                    check()
                    if next(steps) > 2 * MAX_FILES:  # con las carpetas
                        raise Unchecked("tiene demasiados archivos")
                    path = os.path.join(at, entry.name)
                    if entry.is_dir(follow_symlinks=False):
                        waiting += [] if skips(path + "/") else [path]
                    elif skips(path) or is_of_finder(entry):
                        continue
                    elif entry.is_symlink():
                        raise Unchecked(f"tiene un enlace: {shown(path)}")
                    elif not entry.is_file(follow_symlinks=False):
                        raise Unchecked(f"tiene algo que no es un archivo normal: {shown(path)}")
                    else:
                        found[path] = entry.stat(follow_symlinks=False).st_size
        except OSError as error:
            raise Unchecked(f"no se puede leer: {shown(at)}" if at else "no se puede leer su carpeta") from error
    return found


def is_of_finder(entry: "os.DirEntry[str]") -> bool:
    return entry.name == FINDER and entry.is_file(follow_symlinks=False)


def _is_same(one: str, other: str) -> bool:
    with open(one, "rb", opener=opener) as mine, open(other, "rb", opener=opener) as theirs:
        while True:
            block = mine.read(262_144)
            if block != theirs.read(262_144):
                return False
            if not block:
                return True


def opener(path: str, flags: int) -> int:
    return os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK)


def _bundled(published: str) -> Set[str]:
    """Los paquetes que trae adentro."""
    found: Set[str] = set()
    with contextlib.suppress(OSError):
        for name in os.listdir(os.path.join(published, MODULES)):
            if name[0] == "@":
                found.update(f"{name}/{one}" for one in os.listdir(os.path.join(published, MODULES, name)))
            elif name[0] != ".":
                found.add(name)
    return found


def compare(folder: str, published: str, check: Check, built: Collection[str] = ()) -> None:
    """Falla con lo primero que no es igual. `built` es lo que construyó su script, que puede ser distinto."""
    bundled = _bundled(published)
    scopes = {name.partition("/")[0] for name in bundled if name[0] == "@"}

    def skips(path: str) -> bool:
        """La marca, lo construido, y los paquetes que yarn puso en su node_modules, que se comprueban aparte si hacen falta."""
        first, *rest = path.rstrip("/").split("/")
        if first != MODULES or not bundled:
            return path in (MARK, MODULES, MODULES + "/") or path in built
        if not rest or path.endswith("/") and rest[0] in scopes and len(rest) == 1:
            return False
        return (rest[0] if rest[0][0] != "@" else "/".join(rest[:2])) not in bundled or path in built

    if os.path.islink(folder):
        raise Unchecked(IS_LINK)
    mine, theirs = _files(folder, check, skips), _files(published, check)
    for path in sorted(mine.keys() - theirs.keys()):
        raise Differs("tiene un archivo que el registro no publica", path)
    for path in sorted(theirs.keys() - mine.keys() - set(built)):
        raise Missing("le falta un archivo que publica el registro", path)
    for path, size in sorted(mine.items()):
        check()
        try:
            is_same = size == theirs[path] and _is_same(os.path.join(folder, path), os.path.join(published, path))
        except OSError as error:
            raise Unchecked(f"no se puede leer: {shown(path)}") from error
        if not is_same:
            raise Differs("tiene un archivo distinto del que publica el registro", path)


# --- Lo que publica el registro ---


def _ask(get: Get, address: str) -> bytes:
    try:
        return get(address)
    except NotPublished as error:
        raise Unchecked("el registro público no tiene esa versión") from error
    except Exception as error:  # la red falla de muchas formas, y con ninguna se sabe
        raise Unchecked("no se pudo preguntar al registro público") from error


def question_of(name: str, version: str) -> Question:
    if not (NAME.fullmatch(name) and name.isprintable()):
        raise Unchecked("su nombre no es el de un paquete")
    if not VERSION.fullmatch(version):
        raise Unchecked("no dice qué versión es")
    return name, version


def fetch(question: Question, get: Get, heavy: Optional[threading.Lock] = None) -> bytes:
    """El .tgz de esa versión, con la huella que dice el registro."""
    name, version = question
    answer = _ask(get, f"{REGISTRY}{quote(name, safe='@')}/{quote(version)}")
    try:
        document = json.loads(answer)
        hashes = answer_of(document, name, version).hashes
        address, size, files = (document["dist"].get(one) for one in ("tarball", "unpackedSize", "fileCount"))
        if not address.startswith(REGISTRY):
            raise ValueError
    except (ValueError, TypeError, LookupError, AttributeError, RecursionError) as error:
        raise Unchecked(ODD_ANSWER) from error
    if not any(one.startswith("sha512-") for one in hashes):
        raise Unchecked("el registro público no dice su huella sha512")
    if isinstance(size, int) and size > MAX_SIZE:
        raise Unchecked(TOO_BIG)
    if isinstance(files, int) and files > MAX_FILES:
        raise Unchecked("lo que publica el registro tiene demasiados archivos")
    is_light = isinstance(size, int) and size <= HEAVY
    with heavy if heavy and not is_light else contextlib.nullcontext():
        data = _ask(get, address)
    if len(data) > MAX_SIZE:
        raise Unchecked(TOO_BIG)
    if sha512(data) not in hashes:
        raise Unchecked("lo que se descargó no tiene la huella que dice el registro")
    return data


class _Reader:
    """Lo que hay en un .tgz, sin pasarse de lo que se le permitió abrir: el resto podría no caber en la memoria."""

    def __init__(self, data: bytes) -> None:
        self.file = gzip.GzipFile(fileobj=io.BytesIO(data))
        self.count = self.limit = 0

    def allow(self, size: int) -> None:
        self.limit = self.count + size + MAX_HEADER

    def read(self, size: int) -> bytes:
        block = self.file.read(size)
        self.count += len(block)
        if self.count > self.limit:
            raise Unchecked(TOO_BIG)
        return block


def _path_in(member: tarfile.TarInfo) -> str:
    """Sin la primera carpeta, como yarn. Vacío si es ella."""
    # A una carpeta de nombre largo, en el formato de GNU, Python le deja la barra del final
    first, *rest = (member.name[:-1] if member.isdir() and member.name[-1:] == "/" else member.name).split("/")
    if any(part in ("", ".", "..") for part in (first, *rest)) or not rest and not member.isdir() or not _is_text(member.name):
        raise Unchecked(f"trae un archivo con un nombre que no se entiende: {shown(member.name)}")
    if not (member.isdir() or member.isreg()) or member.issparse():
        raise Unchecked(f"trae algo que no es un archivo ni una carpeta: {shown(member.name)}")
    return "/".join(rest)


def _is_text(name: str) -> bool:
    try:
        return bool(name.encode())
    except UnicodeEncodeError:
        return False


def _write(member: tarfile.TarInfo, content: BinaryIO, path: str) -> None:
    os.makedirs(os.path.dirname(path), mode=0o755, exist_ok=True)
    mode = 0o755 if member.mode & 0o100 else 0o644
    with open(path, "xb", opener=lambda name, flags: os.open(name, flags | os.O_NOFOLLOW, mode)) as file:
        shutil.copyfileobj(content, file)


def unpack(data: bytes, folder: str, check: Check) -> None:
    """Abre un .tgz en una carpeta nueva. Solo archivos y carpetas, y todos adentro de ella."""
    reader = _Reader(data)
    seen: Set[str] = set()
    total = 0
    try:
        os.mkdir(folder, 0o755)
        reader.allow(tarfile.RECORDSIZE)
        with tarfile.open(fileobj=reader, mode="r|", encoding="utf-8", errors="surrogateescape") as tar:
            for count in itertools.count(1):
                check()
                member = tar.next()
                tar.members = []  # si no, los guarda todos
                if member is None:
                    break
                path = _path_in(member)
                total += member.size
                if total > MAX_SIZE:
                    raise Unchecked(TOO_BIG)
                if count > MAX_FILES:
                    raise Unchecked("lo que publica el registro tiene demasiados archivos")
                reader.allow(member.size + tarfile.RECORDSIZE)
                if LEFT_OUT.intersection(path.split("/")) or os.path.basename(path) == FINDER and not member.isdir():
                    continue
                if member.isdir():
                    os.makedirs(os.path.join(folder, path), mode=0o755, exist_ok=True)
                    continue
                key = unicodedata.normalize("NFC", path).casefold()  # en esta Mac, A y a son el mismo archivo
                if key in seen:
                    raise Unchecked(f"trae dos veces el mismo archivo: {shown(path)}")
                seen.add(key)
                _write(member, tar.extractfile(member), os.path.join(folder, path))
            block = b"\0"
            while block:  # Python termina en el primer bloque vacío, y yarn sigue: ahí podría haber más
                reader.allow(tarfile.RECORDSIZE)
                block = tar.fileobj.read(tarfile.RECORDSIZE)
                if block.strip(b"\0"):
                    raise Unchecked(NOT_OPENED)
    except (tarfile.TarError, EOFError, zlib.error, ValueError, RecursionError, gzip.BadGzipFile, FileExistsError,
            NotADirectoryError, IsADirectoryError) as error:
        raise Unchecked(NOT_OPENED) from error
    except OSError as error:
        raise Unchecked(NO_COPY) from error


@contextlib.contextmanager
def private_folder(prefix: str = "npm-guard-") -> Iterator[str]:
    """Una carpeta a la que solo entra la persona. Se borra siempre."""
    try:
        folder = os.path.realpath(tempfile.mkdtemp(prefix=prefix))
    except OSError as error:
        raise Unchecked(NO_COPY) from error
    try:
        yield folder
    finally:
        remove_folder(folder)


def remove_folder(folder: str) -> None:
    """Un script pudo cerrar sus carpetas, bloquear un archivo o hacer miles, una adentro de otra. A los demás archivos no se
    les cambia el permiso: uno puede ser también, por un enlace duro, uno de la persona."""
    with contextlib.suppress(OSError):
        for command in (["/usr/bin/find", folder, *OPEN_ALL], ["/bin/rm", "-rf", folder]):
            subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={},
                           start_new_session=True, check=False)  # en otra sesión, otro Ctrl-C no lo corta
    if os.path.lexists(folder):
        say(f"npm-guard: no se pudo borrar una carpeta temporal: {shown(folder, 300)}")
