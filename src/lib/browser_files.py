"""Los navegadores que se revisan y cómo se leen sus archivos.

Los puede escribir cualquier programa: solo se leen archivos normales, con límite de tamaño, y lo que
existe y no se pudo leer o entender siempre es un error.
"""
import contextlib
import itertools
import json
import os
import plistlib
import stat
import struct
from array import array
from typing import Any, BinaryIO, Dict, List, NamedTuple, Optional

SUPPORT = "Library/Application Support"


class Browser(NamedTuple):
    name: str
    folder: str  # la de sus perfiles, en Application Support
    app: str
    bundle_id: str
    system_folder: str = ""  # la que usa en /Library, si es otra


BROWSERS = (
    Browser("Chrome", "Google/Chrome", "Google Chrome", "com.google.Chrome"),
    Browser("Chrome Beta", "Google/Chrome Beta", "Google Chrome Beta", "com.google.Chrome.beta"),
    Browser("Chrome Canary", "Google/Chrome Canary", "Google Chrome Canary", "com.google.Chrome.canary"),
    Browser("Chromium", "Chromium", "Chromium", "org.chromium.Chromium"),
    Browser("Brave", "BraveSoftware/Brave-Browser", "Brave Browser", "com.brave.Browser"),
    Browser("Edge", "Microsoft Edge", "Microsoft Edge", "com.microsoft.Edge", "Microsoft/Edge"),
    Browser("Arc", "Arc/User Data", "Arc", "company.thebrowser.Browser"),
    Browser("Vivaldi", "Vivaldi", "Vivaldi", "com.vivaldi.Vivaldi"),
    Browser("Opera", "com.operasoftware.Opera", "Opera", "com.operasoftware.Opera"),
    Browser("Dia", "Dia/User Data", "Dia", "company.thebrowser.dia"),
)

MAX_JSON = 8 * 1024 * 1024  # interpretarlo puede gastar 30 veces su tamaño en memoria
MAX_PLIST = 1024 * 1024
MAX_EXPANDED = 4 * 1024 * 1024
MAX_SUBFOLDERS = 1000


class Unreadable(Exception):
    """Existe, pero no se pudo leer."""


class Damaged(Unreadable):
    """Se abrió, pero no se entiende. Su texto dice por qué."""

    def __init__(self, reason: str = "está dañado") -> None:
        super().__init__(reason)


def open_regular(path: str, limit: int) -> Optional[BinaryIO]:
    """None si no existe."""
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK)  # sin NONBLOCK, un FIFO espera para siempre
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as error:
        raise Unreadable(path) from error
    info = os.fstat(descriptor)
    if stat.S_ISREG(info.st_mode) and info.st_size <= limit:
        return open(descriptor, "rb")
    os.close(descriptor)
    raise Damaged("es demasiado grande" if stat.S_ISREG(info.st_mode) else "no es un archivo normal")


def read_regular(path: str, limit: int) -> Optional[bytes]:
    file = open_regular(path, limit)
    if file is None:
        return None
    try:
        with file:
            content = file.read(limit + 1)
    except OSError as error:
        raise Unreadable(path) from error
    if len(content) > limit:  # creció mientras tanto
        raise Damaged("es demasiado grande")
    return content


def parse_json(raw: Any) -> Dict[str, Any]:
    try:
        # Python 3.9 tarda minutos con un número de millones de cifras.
        value = json.loads(raw, parse_int=lambda digits: int(digits) if len(digits) < 19 else None)
    except (ValueError, RecursionError) as error:
        raise Damaged from error
    if not isinstance(value, dict):
        raise Damaged
    return value


def read_json(path: str) -> Optional[Dict[str, Any]]:
    raw = read_regular(path, MAX_JSON)
    return None if raw is None else parse_json(raw)


def is_inflated(raw: bytes) -> bool:
    """Si un plist binario está hecho para que interpretarlo no termine o llene la memoria.

    Miles de referencias pueden apuntar al mismo texto, lista o número: con 14 KB se llenan 20 MB. Aquí se siguen
    todas sin guardar lo que dicen, hasta MAX_EXPANDED. Una lista que se contiene a sí misma no termina, así que
    también pasa. Y una clave que no es texto puede no ser igual ni a sí misma: con miles, Python tarda minutos.
    """
    width, ref_width, top, table = struct.unpack(">6xBB8xQQ", raw[-32:])

    def number(start: int, size: int) -> int:
        return int.from_bytes(raw[start:start + size], "big")

    total = 0
    pending = array("Q", [top])
    while pending:
        start = number(table + pending.pop() * width, width)
        kind, size = raw[start] >> 4, raw[start] & 15
        start += 1
        if kind in (1, 2, 3):  # entero, decimal o fecha: 2 ^ size bytes
            size = 1 << size
        elif kind >= 4 and size == 15:  # el tamaño no cabe ahí: viene después, en 1, 2, 4 u 8 bytes
            digits = 1 << (raw[start] & 3)
            size = number(start + 1, digits)
            start += 1 + digits
        if kind in (6, 13):  # letras de 2 bytes, o una clave y un valor
            size *= 2
        is_container = kind in (10, 13)
        total += size * 8 if is_container else size  # en Python cada referencia ocupa 8 bytes
        if total > MAX_EXPANDED:
            return True
        if is_container:
            refs = [number(start + n * ref_width, ref_width) for n in range(size)]
            keys = refs[:size // 2] if kind == 13 else ()
            if any(raw[number(table + key * width, width)] >> 4 not in (5, 6) for key in keys):
                return True
            pending.extend(refs)
    return False


def read_plist(path: str) -> Dict[str, Any]:
    raw = read_regular(path, MAX_PLIST)
    if raw is None:
        return {}
    value = None
    with contextlib.suppress(Exception):  # con un archivo dañado falla de muchas formas distintas
        # Uno de texto no puede crecer: plistlib no acepta entidades.
        if not raw.startswith(b"bplist00") or not is_inflated(raw):
            value = plistlib.loads(raw)
    if not isinstance(value, dict):
        raise Damaged
    return value


def child(data: Dict[str, Any], *names: str) -> Dict[str, Any]:
    """El objeto que está en esa ruta, o vacío si falta."""
    for name in names:
        data = data.get(name, {})
        if not isinstance(data, dict):
            raise Damaged
    return data


def subfolders(folder: str) -> List[str]:
    """La carpeta y todo lo que tiene dentro: el perfil también puede estar en la raíz. Vacío si no existe."""
    try:
        with os.scandir(folder) as entries:
            names = [entry.name for entry in itertools.islice(entries, MAX_SUBFOLDERS + 1)]
    except (FileNotFoundError, NotADirectoryError):
        return []
    except OSError as error:
        raise Unreadable(folder) from error
    if len(names) > MAX_SUBFOLDERS:
        raise Unreadable(folder)
    return [folder, *(f"{folder}/{name}" for name in sorted(names))]
