"""Las cinco listas de dominios de mac-code-guard: cuáles son, cómo se validan y cómo se elige la que vale en la Mac.

Las de fábrica están en src/repos/data y las instala root. Las que la persona actualizó desde la ventana están en
$ROOT_DIR/etc/lists, también de root: si una está ahí, vale esa. Una lista es texto con una entrada por línea y los
comentarios empiezan con «#». Nunca se ejecuta ni se hace `source`: es un dato que se valida aquí.

El manifiesto de src/repos/data/lists.json dice, por lista, su huella, cuántas entradas tiene, la fecha de su contenido y
la versión de su fuente, que solo tienen las tres públicas. El tamaño máximo de cada archivo es MAX_BYTES.
"""
import errno
import hashlib
import os
import re
import stat
from datetime import date
from typing import Dict, Mapping, Optional

LISTS = ("known.txt", "pass_through.txt", "suffixes.txt", "shared_hosting.txt", "rdap.txt")
CURATED = ("known.txt", "pass_through.txt")  # se editan a mano: no tienen versión de una fuente
PUBLISHED = ("suffixes.txt", "shared_hosting.txt", "rdap.txt")  # las escribe tools/update-domains.py
MAX_BYTES = 5_000_000  # de cada archivo, como en tools/update-domains.py
ENTRIES = ("sha256", "count", "date", "version")  # lo que dice el manifiesto de cada lista

# Las mismas reglas que tools/update-domains.py. No se importa de tools/: src/lib es lo que se instala.
MAX_SUFFIX = 10  # partes de la regla más larga, como en domains.py
RULE = re.compile(r"(?:!|\*\.)?(?:[a-z0-9_-]+\.){0,%d}[a-z0-9-]+" % (MAX_SUFFIX - 2))
NAME = re.compile(r"(?=.{4,253}\Z)(?:[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?\.)+[a-z][a-z0-9-]*[a-z0-9]")
ENDING = re.compile(r"[a-z0-9-]+")
SERVER = re.compile(r"https://[a-z0-9.-]+(?::\d+)?/(?:[\w.~-]+/)*", re.A)
VERSION = re.compile(r"[\w:.-]{1,40}", re.A)
VERSION_LINE = re.compile(r"^#.*versión ([\w:.-]{1,40})\.", re.M)
DATE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")
SHA256 = re.compile(r"[0-9a-f]{64}\Z")


class Invalid(ValueError):
    """Una lista que no sirve. El texto dice cuál es y por qué."""


def _quoted(text: str) -> str:
    """Un nombre que se rechazó: corto, en una línea y sin caracteres que engañen a la Terminal."""
    safe = "".join(letter if letter.isprintable() else "?" for letter in text[:60])
    return f"«{safe}{'…' if len(text) > 60 else ''}»"


def _check_name(name: str) -> None:
    if name not in LISTS:
        raise Invalid(f"{_quoted(name)} no es una de las cinco listas.")


def is_entry(name: str, line: str) -> bool:
    """Si la línea, sin su salto, es una entrada con el formato que ya entiende el lector de esa lista."""
    if name in CURATED:
        return bool(NAME.fullmatch(line))
    if name == "rdap.txt":
        ending, _, server = line.partition(" ")
        return bool(ENDING.fullmatch(ending) and SERVER.fullmatch(server))
    return bool(RULE.fullmatch(line))


def validate(name: str, raw: bytes) -> Dict[str, object]:
    """Lo que se sabe de una lista que sirve: su huella, sus entradas y la versión de su fuente.

    Lanza Invalid si está vacía, pasa de MAX_BYTES, no es texto, tiene una línea que no es una entrada, repite una entrada,
    o no dice de qué versión es cuando sale de una fuente pública. Los comentarios y las líneas vacías no son entradas.
    """
    _check_name(name)
    if not isinstance(raw, (bytes, bytearray)):
        raise Invalid(f"{name} no es un archivo.")
    raw = bytes(raw)
    if not raw:
        raise Invalid(f"{name} está vacía.")
    if len(raw) > MAX_BYTES:
        raise Invalid(f"{name} pasa de {MAX_BYTES // 1_000_000} MB.")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise Invalid(f"{name} no es texto.") from None
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    entries: Dict[str, bool] = {}  # diccionario: sin repetidas y en orden
    endings: Dict[str, bool] = {}
    version: Optional[str] = None
    for number, line in enumerate(lines, 1):
        if not line:
            continue
        if line.startswith("#"):
            if version is None and not entries and name in PUBLISHED:  # la versión va en el comentario de cabecera
                found = VERSION_LINE.search(line)
                version = found[1] if found else None
            continue
        if not is_entry(name, line):
            raise Invalid(f"{name}, línea {number}: no se entiende.")
        if line in entries:
            raise Invalid(f"{name}, línea {number}: está repetida.")
        entries[line] = True
        if name == "rdap.txt":
            ending = line.partition(" ")[0]
            if ending in endings:
                raise Invalid(f"{name}, línea {number}: la terminación {ending} está repetida.")
            endings[ending] = True
    if not entries:
        raise Invalid(f"{name} no tiene entradas.")
    if name in PUBLISHED and not version:
        raise Invalid(f"{name} no dice de qué versión es.")
    return {"sha256": hashlib.sha256(raw).hexdigest(), "count": len(entries), "version": version}


def _regular(path: str) -> bool:
    """Si ahí hay un archivo normal, y no una carpeta ni un enlace."""
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return False


def resolve(name: str, data_dir: str, overlay: Optional[str]) -> str:
    """La ruta de la lista que vale: la actualizada, si está en `overlay`, y si no la de fábrica, que está en `data_dir`."""
    _check_name(name)
    if overlay:
        updated = os.path.join(overlay, name)
        if _regular(updated):
            return updated
    return os.path.join(data_dir, name)


def read(name: str, data_dir: str, overlay: Optional[str]) -> bytes:
    """Los bytes de la lista que vale. No sigue enlaces ni lee carpetas, y no lee más de MAX_BYTES."""
    path = resolve(name, data_dir, overlay)
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY)
    except FileNotFoundError:
        raise
    except OSError as error:
        reason = "es un enlace" if error.errno == errno.ELOOP else error.strerror
        raise Invalid(f"{name} no se puede abrir ({reason}).") from error
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise Invalid(f"{name} no es un archivo.")
        pieces = []
        left = MAX_BYTES + 1
        while left > 0:
            piece = os.read(descriptor, min(left, 1 << 16))
            if not piece:
                break
            pieces.append(piece)
            left -= len(piece)
        data = b"".join(pieces)
    except OSError as error:
        raise Invalid(f"{name} no se puede leer ({error.strerror}).") from error
    finally:
        os.close(descriptor)
    if len(data) > MAX_BYTES:
        raise Invalid(f"{name} pasa de {MAX_BYTES // 1_000_000} MB.")
    return data


def is_date(text: object) -> bool:
    """Si es una fecha como «2026-12-29»."""
    if not isinstance(text, str) or not DATE.fullmatch(text):
        return False
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return True


def manifest(data_dir: str, dates: Mapping[str, str]) -> Dict[str, object]:
    """El manifiesto de las cinco listas, con la forma que tiene src/repos/data/lists.json.

    `dates` trae la fecha del contenido de cada lista: la de su último cambio. Lanza Invalid si a una le falta la fecha o
    la lista no valida.
    """
    lists: Dict[str, object] = {}
    for name in LISTS:
        when = dates.get(name)
        if not is_date(when):
            raise Invalid(f"falta la fecha de {name}.")
        info = validate(name, read(name, data_dir, None))
        lists[name] = {"sha256": info["sha256"], "count": info["count"], "date": when, "version": info["version"]}
    return {"version": 1, "lists": lists}


def entry_errors(name: str, entry: object) -> Optional[str]:
    """Por qué no sirve la parte de una lista en el manifiesto, o None si sirve."""
    if not isinstance(entry, dict):
        return "no es un objeto"
    if set(entry) != set(ENTRIES):
        return "no tiene los mismos datos que las demás"
    if not isinstance(entry["sha256"], str) or not SHA256.fullmatch(entry["sha256"]):
        return "la huella no sirve"
    count = entry["count"]
    if isinstance(count, bool) or not isinstance(count, int) or count < 1:
        return "la cantidad de entradas no sirve"
    if not is_date(entry["date"]):
        return "la fecha no sirve"
    version = entry["version"]
    if name in PUBLISHED:
        if not isinstance(version, str) or not VERSION.fullmatch(version):
            return "no dice de qué versión es"
    elif version is not None:
        return "no debería decir de qué versión es"
    return None


def manifest_errors(manifest: Mapping[str, object]) -> Optional[str]:
    """Por qué no sirve un manifiesto de listas, en una frase para la persona, o None si sirve."""
    if not isinstance(manifest, dict):
        return "El manifiesto de listas no se entiende."
    version = manifest.get("version")
    if isinstance(version, bool) or version != 1:
        return "El manifiesto de listas es de una versión que mac-code-guard no entiende."
    lists = manifest.get("lists")
    if not isinstance(lists, dict):
        return "El manifiesto de listas no se entiende."
    missing = [name for name in LISTS if name not in lists]
    if missing:
        return f"Al manifiesto de listas le falta {', '.join(missing)}."
    others = sorted(name for name in lists if name not in LISTS)
    if others:
        return f"El manifiesto de listas nombra {', '.join(others)}, que no es una de las cinco listas."
    for name in LISTS:
        problem = entry_errors(name, lists[name])
        if problem:
            return f"El manifiesto de listas no sirve para {name}: {problem}."
    return None
