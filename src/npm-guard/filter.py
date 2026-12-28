"""El filtro de yarn 1: un registro de paquetes en 127.0.0.1 que esconde las versiones que todavía no esperaron lo suficiente.

yarn 1 no tiene una espera propia. npm-guard.zsh abre este programa mientras corre yarn, y le dice a yarn que pregunte aquí.
Por cada paquete se le pide al registro público su documento, y a yarn se le da el mismo sin las versiones nuevas: yarn elige
una anterior. Los paquetes los descarga yarn por su cuenta, sin pasar por aquí. Un `npm install` dentro de un script de yarn
también pregunta aquí.

Uso: filter.py --days N --registry URL --report ARCHIVO [--cafile ARCHIVO]
         Escribe en una línea el puerto donde atiende. Termina cuando se cierra su entrada, con Ctrl-C o si muere quien lo
         abrió. ARCHIVO se crea para anotar lo que se escondió y lo que falló: no puede existir. URL es uno de los dos
         registros públicos. El proxy es el de HTTPS_PROXY, y --cafile agrega los certificados de una empresa.
     filter.py --explain ARCHIVO
         Dice por qué yarn pudo detenerse, con lo que se anotó ahí.
     filter.py --private ARCHIVO URL CAFILE PAQUETE…
         Lo mismo y, de esos paquetes, nombra los que el registro no muestra sin una contraseña, y dice cómo seguir. El filtro
         no los puede pedir, y yarn no le da la contraseña. CAFILE puede ir vacío.
Sale con 2 si el uso es incorrecto, y con 3 si no pudo empezar o leer ARCHIVO. Con las dos últimas, con 1 si no hay nada que
decir.

El documento de un paquete lo escribe en parte quien lo publica, y puede ocupar decenas de MB: se lee por partes, con límites,
y nunca está entero en la memoria. Lo que no se entiende no pasa: se le dice a yarn que falló, y yarn se detiene.
"""
import base64
import bisect
import contextlib
import heapq
import http.client
import http.server
import json
import os
import re
import select
import signal
import socket
import socketserver
import ssl
import sys
import tempfile
import threading
import time
import zlib
from datetime import datetime, timedelta
from typing import Callable, Dict, Iterable, Iterator, List, NamedTuple, Optional, Sequence, Set, Tuple
from urllib.parse import quote, unquote, urlsplit

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "lib")]

from specs import vkey  # noqa: E402

YARNPKG, NPMJS = "https://registry.yarnpkg.com", "https://registry.npmjs.org"
MAX_DAYS = 365

# Lo más que se acepta de un documento. El 2026-12-23, el más grande de los conocidos ocupaba 78 MB
MAX_DOCUMENT = 200_000_000
MAX_VALUE = 300_000       # de un valor, como una versión entera. La más grande de las que se midieron tenía 8 KB
MAX_MEMBERS = 50_000      # versiones, fechas o etiquetas. El que más tenía de los que se midieron, 10 682
MAX_READING = 20          # segundos de procesador para leer uno. El de 38 MB toma menos de 1
MAX_IN_MEMORY = 262_144   # de lo que llega comprimido. Lo que pase va a un archivo temporal
PIECE = 65_536
AT_ONCE = 8               # pedidos a la vez, los mismos que hace yarn
READ_AT_ONCE = 2          # de esos, documentos que se leen: Python usa un solo procesador, y así ocupan menos memoria
MAX_OPEN = 128            # conexiones abiertas

# yarn se cansa si pasan 30 segundos sin recibir nada, y lo pide otra vez, hasta cinco. Con QUIET más corto recibe antes una
# respuesta, aunque no le sirvan las señales de PATIENCE. Las necesita lo que espera su turno, o tarda más en llegar entero
QUIET = 25                # segundos sin nada útil del registro, entre todas sus direcciones y los intentos
MAX_WAIT = 180            # segundos en total para un documento, también los de esperar su turno
CONNECT = 3               # de esos, los que tiene cada dirección del registro, como mínimo
KEPT = 8                  # y los de una conexión que ya estaba abierta: puede ser de antes de cambiar de red
PATIENCE = 8              # segundos sin decirle nada a yarn
PAUSES = (0.5, 2)         # segundos antes de pedir otra vez lo que falló
FIRST = 10                # segundos para el primer pedido de una conexión: yarn la abre cuando ya lo tiene
IDLE = 300                # y para los que siguen
MAX_LOOKING = 10          # para saber qué paquetes no muestra el registro
LOOK = 0.5                # cada cuántos segundos se mira si se pasó el plazo, y si vive quien abrió este programa

MAX_REPORT = 1_000_000
LAST_REPORT = 100_000     # de esos, los que se guardan para lo que falló: es lo que detiene a yarn
MAX_NOTED = 10            # versiones escondidas que se anotan de cada paquete
MAX_SHOWN = 5             # paquetes que se muestran
MAX_CAUSES = 3
MAX_NAMES = 100           # paquetes por los que se pregunta si son privados. yarn.py manda uno más si hay más
MAX_NAME = 214            # el límite de npm
MAX_VERSION = 64          # de una versión que se anota

NAME = r"(?:@[\w~!'()*-][\w.~!'()*-]*/)?[\w~!'()*-][\w.~!'()*-]*"  # hay nombres viejos con estos signos
VERSION = r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?"
DATE = r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?Z"
IS_NAME, IS_VERSION, IS_DATE = (re.compile(form, re.A) for form in (NAME, VERSION, DATE))
IS_DOWNLOAD = re.compile(rf"{NAME}/-/[\w~!'()*-][\w.~!'()*+-]*\.tgz", re.A)
SERVER = re.compile(r"https?://registry\.npmjs\.org(?=/)")
TARBALL = re.compile(r'"tarball":("[^"\\]*")')
# Lo que yarn usa de una versión y el documento corto, que es el que pide sin el filtro, no trae: con `flat` se detiene
# (cli.js:36798), y `prebuiltVariants` va a yarn.lock (cli.js:3177)
UNSEEN = {"flat", "prebuiltVariants"}
NOWHERE = "0.0.0-0"  # la más baja de todas. Casi ningún rango la acepta: «*» no, y «>=0.0.0-0» sí
SPACE = re.compile(r"[ \t\r\n]*")
OUTSIDE, INSIDE = re.compile(r'[^"\[\]{}]*'), re.compile(r'[^"\\]*')  # hasta lo próximo que cuenta, fuera y dentro de un texto
AFTER_VALUE = frozenset(",:]} \t\r\n")
MONTHS = "ene feb mar abr may jun jul ago sept oct nov dic".split()

# Por qué falló un paquete. También puede ser el código con el que respondió el registro. Quitar la espera se ofrece solo si un
# paquete quedó sin versiones por ella: con lo que no se entiende, sin una fecha o con otro certificado, es lo que quiere quien
# ataca. Si le quedan otras, yarn pudo fallar por algo distinto
NOTHING_OLD, MISSING, NETWORK, SILENT, CERTIFICATE, ODD = "none", "missing", "network", "silent", "certificate", "odd"
CHECK_CONNECTION = "Revisa tu conexión y repite la orden."
TELL_OWNER = "Espera unas horas y, si sigue igual, avisa a quien mantiene el paquete."
WITHOUT_WAITING = "Si la necesitas ahora, repite la orden con --no-time-gate."
FAILURES = {
    NETWORK: ("se cortó la conexión, o no hay internet", CHECK_CONNECTION),
    SILENT: ("no contestó a tiempo", CHECK_CONNECTION),
    CERTIFICATE: ("su certificado no es de confianza. Pasa en la red de algunas empresas",
                  "Prueba en otra red. Si es la de tu empresa, pregunta ahí por su certificado para yarn."),
    ODD: ("mandó algo que no se entiende, o demasiado grande",
          f"Así no se sabe desde cuándo existen sus versiones. {TELL_OWNER}"),
}

Pairs = List[Tuple[str, str]]  # versiones escondidas y su fecha, o «?» u ODD
Edit = Tuple[int, int, bytes]  # desde qué byte, hasta cuál, y lo que va en su lugar
Spans = Tuple[Tuple[int, int], ...]
Waiting = Callable[[], None]  # se llama seguido mientras yarn espera


class Refused(Exception):
    """A yarn se le dice que ese paquete falló. El motivo es uno de los de arriba."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class Gone(Exception):
    """yarn cerró la conexión."""


class CannotStart(Exception):
    pass


def days_text(days: int) -> str:
    return "1 día" if days == 1 else f"{days} días"


def sentence(name: str, reason: str, days: int) -> str:
    """Qué pasó con ese paquete, sin el punto."""
    if reason == NOTHING_OLD:
        return f"«{name}» no tiene ninguna versión con más de {days_text(days)}"
    if reason == MISSING:
        return f"«{name}» no está en el registro público, o es privado"
    why = FAILURES[reason][0] if reason in FAILURES else f"respondió con el código {reason}"
    return f"no se pudo leer «{name}» en el registro público: {why}"


# --- El documento de un paquete ---


def _not_json(name: str) -> None:
    raise ValueError(name)  # NaN e Infinity: Python los lee, y yarn no


class Reader:
    """Lee un JSON por partes, de a un valor, y sabe en qué byte va. En latin-1 cada byte es una letra."""

    # Los números no se usan, y convertir uno de millones de cifras tardaría horas
    DECODER = json.JSONDecoder(parse_int=len, parse_float=len, parse_constant=_not_json)
    BIG = threading.Lock()  # un valor grande ocupa muchas veces su tamaño: hay uno a la vez

    def __init__(self, pieces: Iterable[bytes]) -> None:
        self.pieces, self.text, self.at, self.before = iter(pieces), "", 0, 0
        self.key_at = self.value_at = 0  # dónde empieza la última clave, y el último valor
        self.started = time.thread_time()

    @property
    def place(self) -> int:
        return self.before + self.at

    def _more(self, start: Optional[int] = None) -> None:
        """Lee otra parte, y olvida lo que está antes de `start`, o de donde va."""
        start = self.place if start is None else start
        found, size = [self.text[start - self.before:]], 0
        for piece in self.pieces:
            found.append(piece.decode("latin-1"))
            size += len(piece)
            if size >= PIECE:
                break
        if not size or time.thread_time() - self.started > MAX_READING:
            raise Refused(ODD)
        self.at, self.before, self.text = self.place - start, start, "".join(found)

    def peek(self) -> str:
        while True:
            self.at = SPACE.match(self.text, self.at).end()
            if self.at < len(self.text):
                return self.text[self.at]
            self._more()

    def _take(self, expected: str) -> str:
        sign = self.peek()
        if sign not in expected:
            raise Refused(ODD)
        self.at += 1
        return sign

    def _decode(self) -> object:
        """El valor que sigue, si está entero en lo que ya se leyó y bien escrito. Si no, ValueError."""
        is_big = len(self.text) - self.at > 4 * PIECE
        with self.BIG if is_big else contextlib.nullcontext():
            found, end = self.DECODER.raw_decode(self.text, self.at)
        if self.text[end:end + 1] not in AFTER_VALUE:  # puede ser un número a medias, como «1.5e-»
            raise ValueError
        self.value_at, self.at = self.place, end
        return found

    def value(self) -> object:
        """El valor que sigue. Hasta el próximo, su texto está en `text`, desde `value_at` hasta `place`."""
        self.peek()
        while True:
            with contextlib.suppress(ValueError):
                return self._decode()
            if len(self.text) - self.at > MAX_VALUE:
                raise Refused(ODD)
            self._more()

    def part(self) -> object:
        """Un valor que escribió quien publica el paquete: aunque no se entienda, no impide leer lo que sigue. None si es muy
        grande o tiene demasiados niveles, y ValueError si está mal escrito."""
        if self.peek() not in '"[{':
            return self.value()
        start = self.place
        with contextlib.suppress(ValueError, RecursionError):
            return self._decode()
        self._find_end(start)
        self.value_at = start
        if self.place - start <= MAX_VALUE:
            with self.BIG, contextlib.suppress(RecursionError):
                return self.DECODER.decode(self.text[start - self.before:self.at])
        return None

    def _find_end(self, start: int) -> None:
        """Pasa el valor que empieza ahí contando corchetes y comillas. Uno bien escrito termina en el mismo lugar para yarn, y
        con uno mal escrito yarn no lee nada. Si es muy grande, no lo guarda."""
        depth, is_inside = 0, False
        while depth or is_inside or self.place == start:
            self.at = (INSIDE if is_inside else OUTSIDE).match(self.text, self.at).end()
            sign = self.text[self.at:self.at + 1]
            if not sign or sign == "\\" and self.at + 1 == len(self.text):
                self._more(start if self.place - start <= MAX_VALUE else None)
                continue
            self.at += 2 if sign == "\\" else 1
            is_inside ^= sign == '"'
            depth += (sign in "[{") - (sign in "]}")

    def members(self) -> Iterator[str]:
        """Las claves del objeto que sigue. Hay que leer el valor de cada una antes de pedir la otra."""
        sign, count = self._take("{"), 0
        if self.peek() == "}":
            sign = self._take("}")
        while sign != "}":
            count += 1
            if count > MAX_MEMBERS:
                raise Refused(ODD)
            key = self.value()
            if not isinstance(key, str):
                raise Refused(ODD)
            self.key_at = self.value_at
            self._take(":")
            yield key
            sign = self._take(",}")

    def inside(self, version: dict) -> Tuple[int, int, Spans]:
        """De la versión que se acaba de leer: dónde está el servidor de npm en su dirección para descargarla, o 0, y qué se le
        quita. Puede tener otras direcciones iguales, que yarn no usa. ValueError si no se pudo buscar."""
        first, dist = self.value_at - self.before, version.get("dist")
        address = dist.get("tarball") if isinstance(dist, dict) else None
        server = SERVER.match(address) if isinstance(address, str) else None
        found, cuts = [], ()
        if server:
            found = [one.start(1) for one in TARBALL.finditer(self.text, first, self.at) if one[1] == f'"{address}"']
        if server and len(found) != 1 or not UNSEEN.isdisjoint(version):  # casi nunca, y es más lento
            try:
                place, cuts = _walk(self.text[first:self.at])
            except (RecursionError, Refused) as error:  # tiene casi el máximo de niveles, o demasiados campos
                raise ValueError from error
            found = [first + place]
        start = self.before + found[0] + 1 if server and SERVER.match(self.text, found[0] + 1) else 0
        return start, start and start + server.end(), tuple((self.value_at + one, self.value_at + end) for one, end in cuts)

    def end(self) -> None:
        if SPACE.fullmatch(self.text, self.at) is None or any(piece.strip(b" \t\r\n") for piece in self.pieces):
            raise Refused(ODD)


def _walk(version: str) -> Tuple[int, Spans]:
    """En el texto de una versión, dónde empieza `dist.tarball`, y lo que hay que quitar."""
    reader, place, members = Reader([version.encode("latin-1")]), 0, []
    for key in reader.members():
        start = reader.key_at
        if key == "dist" and reader.peek() == "{":
            for name in reader.members():
                reader.value()
                place = reader.value_at if name == "tarball" else place
        else:
            reader.value()
        members.append((start, reader.place, key in UNSEEN))
    return place, tuple((start, end) for start, end, _ in without(members))


class Version(NamedTuple):
    name: str
    start: int
    end: int
    is_deprecated: bool
    server_at: int = 0  # el de la dirección para descargarla. 0 si no es el de npm
    server_end: int = 0
    cuts: Spans = ()


class Tag(NamedTuple):
    name: str
    start: int
    value_at: int
    end: int
    version: object


class Document:
    """Qué versiones, fechas y etiquetas tiene, y dónde. Solo cuentan las del primer nivel: lo que hay dentro de una versión
    lo escribe quien la publica.

    Hay paquetes con más de 10 000 versiones: de cada una se guarda lo mínimo."""

    def __init__(self, pieces: Iterable[bytes], limit: datetime) -> None:
        self.versions: List[Version] = []
        self.old: Set[str] = set()  # las que ya esperaron, y se entienden
        self.odd: Set[str] = set()  # las que ya esperaron, y no
        self.dates: Dict[str, str] = {}  # de las otras. «?» si no se entiende
        self.tags: List[Tag] = []
        self.reader, self.limit = Reader(pieces), limit
        left = {"versions": self._read_versions, "time": self._read_dates, "dist-tags": self._read_tags}
        known = tuple(left)
        for key in self.reader.members():
            if key in known:
                if key not in left:  # está dos veces: no se sabe con cuál se queda yarn
                    raise Refused(ODD)
                left.pop(key)()
            else:
                self.reader.part()
        self.reader.end()
        if "versions" in left:
            raise Refused(ODD)
        self.odd &= self.old
        self.old -= self.odd

    def _read_versions(self) -> None:
        reader = self.reader
        for name in reader.members():
            start, found = reader.key_at, ()
            with contextlib.suppress(ValueError):
                found = self._read_version()
            if not found:
                self.odd.add(name)
            self.versions.append(Version(name, start, reader.place, *(found or (False,))))

    def _read_version(self) -> tuple:
        """Lo que se guarda de la que sigue, o () si no es una. Aparte, para que no haya dos enteras a la vez en la memoria."""
        manifest = self.reader.part()
        return (bool(manifest.get("deprecated")), *self.reader.inside(manifest)) if isinstance(manifest, dict) else ()

    def _read_dates(self) -> None:
        for name in self.reader.members():
            date = self.reader.value()
            if name[:1].isdigit():  # las otras son «created», «modified» y «unpublished»
                if name in self.old or name in self.dates:
                    raise Refused(ODD)
                if is_old(date, self.limit):
                    self.old.add(name)
                else:
                    self.dates[name] = date if isinstance(date, str) and IS_DATE.fullmatch(date) else "?"

    def _read_tags(self) -> None:
        reader = self.reader
        for name in reader.members():
            start, version = reader.key_at, reader.value()
            self.tags.append(Tag(name, start, reader.value_at, reader.place, version))


def is_old(date: object, limit: datetime) -> bool:
    """`limit` no tiene fracciones de segundo, y las de la fecha no se miran: con «menor» nunca pasa una que no llegó."""
    if not isinstance(date, str) or not IS_DATE.fullmatch(date):
        return False
    try:
        return datetime.fromisoformat(date[:19]) < limit
    except ValueError:
        return False


# --- Lo que se le da a yarn ---


class Choice(NamedTuple):
    edits: Iterator[Edit]
    count: int  # cuántas versiones se esconden
    noted: Pairs  # de esas, las que se anotan
    is_nothing_left: bool


def without(members: Iterable[Tuple[int, int, bool]]) -> Iterator[Edit]:
    """Cómo quitar de un objeto los miembros con True, con su coma. El primero que queda no lleva una antes."""
    last, has_kept = 0, False
    for start, end, is_out in members:
        if is_out:
            yield last or start, end, b""
        elif last and not has_kept:
            yield last, start, b""
        has_kept, last = has_kept or not is_out, end


def lowered(document: Document, tops: Iterable[str]) -> Dict[str, str]:
    """A cuál baja una etiqueta que estaba en cada una de esas: la más alta de las que quedan, sin pasar de ella. Una que no era
    de prueba no baja a una de prueba. Una obsoleta es lo último: muchas lo son porque se les encontró algo malo.

    De todas las versiones, que pueden ser miles, solo se guarda la mejor hasta cada una de esas."""
    keys = {version: vkey(version) for version in tops}
    steps = sorted({key for key in keys.values() if key})
    best: Dict[Tuple[bool, int], tuple] = {}  # con las de prueba o sin ellas, y hasta cuál de `steps`
    for one in document.versions if steps else ():
        key = vkey(one.name) if one.name in document.old else None
        place = bisect.bisect_left(steps, key) if key else len(steps)
        if place < len(steps):
            for has_pre in (True, False)[:1 + key[3]]:
                best[has_pre, place] = max(best.get((has_pre, place), ()), (not one.is_deprecated, key, one.name))
    for place in range(1, len(steps)):
        for has_pre in (True, False):
            best[has_pre, place] = max(best.get((has_pre, place), ()), best.get((has_pre, place - 1), ()))
    found = {version: best.get((not key[3], bisect.bisect_left(steps, key))) for version, key in keys.items() if key}
    return {version: one[-1] for version, one in found.items() if one}


def choose(document: Document, to_yarnpkg: bool) -> Choice:
    """Qué cambia en ese documento. Con `to_yarnpkg`, los paquetes se descargan de ahí: yarn lo cambia solo cuando su registro
    es el que trae, y con el filtro no lo es."""
    versions, old = document.versions, document.old
    new = [one.name for one in versions if one.name not in old]
    if document.odd and not old:
        raise Refused(ODD)
    edits = [without((one.start, one.end, one.name not in old) for one in versions),
             ((*cut, b"") for one in versions if one.name in old for cut in one.cuts)]
    if to_yarnpkg:
        server = YARNPKG.encode()
        edits.append((one.server_at, one.server_end, server) for one in versions if one.server_at and one.name in old)
    if new:
        edits += _lower_tags(document, {*new})
    return Choice(heapq.merge(*edits), len(new), _to_note(document, new), len(new) == len(versions) > 0)


def _lower_tags(document: Document, new: Set[str]) -> List[Iterable[Edit]]:
    """La que no tiene a cuál bajar se quita, menos `latest`: sin ella, yarn instala la última del documento, cualquiera que
    sea. Va a una que no existe, y así se detiene. En la que se escondió, también se detendría con «^1.0.0-beta.1» cuando sale
    la 1.0.0, aunque haya otra beta que ya esperó: antes que las otras, mira si `latest` cumple el rango."""
    hidden = [tag for tag in document.tags if isinstance(tag.version, str) and tag.version in new]
    lower = lowered(document, {tag.version for tag in hidden})
    is_real = any(one.name == NOWHERE and one.name in document.old for one in document.versions)
    nowhere = {} if is_real else {"latest": NOWHERE}  # si existe, yarn la instalaría: `latest` se queda como está
    moved = [(tag, lower.get(tag.version) or nowhere.get(tag.name)) for tag in hidden]
    lost = {tag.start for tag, lower in moved if not lower and tag.name != "latest"}
    return [without((tag.start, tag.end, tag.start in lost) for tag in document.tags),
            [(tag.value_at, tag.end, json.dumps(lower, ensure_ascii=False).encode("latin-1")) for tag, lower in moved if lower]]


def _to_note(document: Document, new: Iterable[str]) -> Pairs:
    """La que esperaba quien no escribió una versión, después las más altas, y al menos una de las que no se entienden. Lo que
    no tiene la forma de siempre, no."""
    latest = [tag.version for tag in document.tags if tag.name == "latest"]
    names = [name for name in new if len(name) <= MAX_VERSION and IS_VERSION.fullmatch(name)]
    order = heapq.nlargest(MAX_NOTED, names, key=lambda name: (name in latest, vkey(name)))
    odd = heapq.nlargest(1, (name for name in names if name in document.odd), key=vkey)
    order = [*dict.fromkeys([*order[:MAX_NOTED - 1], *odd, *order])][:MAX_NOTED]
    return [(name, ODD if name in document.odd else document.dates.get(name, "?")) for name in order]


def edited(pieces: Iterable[bytes], edits: Iterator[Edit]) -> Iterator[bytes]:
    """El documento con esos cambios, que van en orden y no se tocan. Lo demás sale byte por byte."""
    start, end, new = next(edits, (None, None, b""))
    at, out = 0, bytearray()
    for piece in pieces:
        done, size = 0, len(piece)
        while start is not None and start < at + size:
            out += piece[done:max(done, start - at)]
            out += new
            new = b""  # si el cambio sigue en el próximo pedazo, ya se escribió
            done = max(done, min(end - at, size))
            if end > at + size:
                break
            start, end, new = next(edits, (None, None, b""))
        out += piece[done:]
        at += size
        if len(out) >= PIECE:
            yield bytes(out)
            out.clear()
    yield bytes(out)


# --- El registro público ---


class Body:
    """Lo que contestó el registro, comprimido como llegó: en la memoria o, si es grande, en un archivo temporal sin nombre."""

    def __init__(self) -> None:
        self.file, self.size, self.is_gzip = tempfile.SpooledTemporaryFile(MAX_IN_MEMORY), 0, False

    def add(self, piece: bytes) -> None:
        self.size += len(piece)
        if self.size > MAX_DOCUMENT:
            raise Refused(ODD)
        self.file.write(piece)

    def pieces(self) -> Iterator[bytes]:
        self.file.seek(0)
        unzip, size = zlib.decompressobj(31) if self.is_gzip else None, 0
        for data in iter(lambda: self.file.read(PIECE), b""):
            while data:
                try:
                    piece = unzip.decompress(data, PIECE) if unzip else data
                except zlib.error as error:
                    raise Refused(ODD) from error
                data = unzip.unconsumed_tail if unzip else b""
                size += len(piece)
                if size > MAX_DOCUMENT:
                    raise Refused(ODD)
                yield piece


class Proxy(NamedTuple):
    host: str
    port: int
    headers: Dict[str, str]


def proxy_for(host: str) -> Optional[Proxy]:
    """El que dice la persona en su entorno, como lo lee yarn 1 (`getProxyFromURI`)."""
    read = os.environ.get
    address = read("HTTPS_PROXY") or read("https_proxy") or read("HTTP_PROXY") or read("http_proxy")
    direct = read("NO_PROXY") or read("no_proxy") or ""
    zones = [zone.strip().lower().partition(":") for zone in direct.split(",")]
    if not address or direct == "*" or any(
            zone.strip(".") and f".{host}".endswith("." + zone.lstrip(".")) and port in ("", "443") for zone, _, port in zones):
        return None
    try:
        parts = urlsplit(address if "://" in address else f"http://{address}")
        if parts.scheme != "http" or not parts.hostname:
            raise ValueError
        user = f"{unquote(parts.username or '')}:{unquote(parts.password or '')}"
        secret = {"Proxy-Authorization": "Basic " + base64.b64encode(user.encode()).decode()} if user != ":" else {}
        return Proxy(parts.hostname, parts.port or 80, secret)
    except ValueError:  # sin mostrarlo: puede tener una contraseña
        raise CannotStart("el filtro de yarn no puede usar el proxy de HTTPS_PROXY: solo se entiende uno que empiece con "
                          "http://") from None


class Clock:
    """El plazo de un paquete: MAX_WAIT desde que yarn lo pide y, desde que tiene su turno, QUIET sin nada útil del registro."""

    def __init__(self) -> None:
        self.end = time.monotonic() + MAX_WAIT
        self.heard = self.end  # la última vez que llegó algo útil, o cuándo fue su turno. Todavía no cuenta

    def left(self) -> float:
        return min(self.heard + QUIET, self.end) - time.monotonic()


def reach(address: Tuple[str, int], clock: Clock) -> socket.socket:
    """Como socket.create_connection, que le da el tiempo entero a cada una de las direcciones que tenga ese nombre."""
    places = socket.getaddrinfo(*address, type=socket.SOCK_STREAM)
    problem: OSError = socket.timeout()  # si ya no queda tiempo para ninguna
    for others, (*_, place) in zip(reversed(range(len(places))), places):
        if clock.left() > 0:
            try:
                found = socket.create_connection(place[:2], max(clock.left() / (others + 1), CONNECT))
                found.settimeout(QUIET)
                return found
            except OSError as error:
                problem = error
    raise problem


def path_of(name: str) -> str:
    return "/" + quote(name, safe="@/").replace("/", "%2f")


class Registry:
    """Uno de los dos públicos, siempre por https. Las conexiones quedan abiertas: sin eso, el registro corta algunas."""

    HEADERS = {"Accept": "application/json", "Accept-Encoding": "gzip", "User-Agent": "npm-guard"}  # nada de lo que mandó yarn

    def __init__(self, address: str, cafile: str) -> None:
        self.host = urlsplit(address).hostname
        self.proxy = proxy_for(self.host)
        self.free: List[http.client.HTTPSConnection] = []
        try:
            self.context = ssl.create_default_context()
            if cafile:
                self.context.load_verify_locations(cafile)
        except OSError as error:
            raise CannotStart("el filtro de yarn no pudo leer los certificados") from error

    def _connection(self, clock: Clock) -> Tuple[http.client.HTTPSConnection, bool]:
        """Una, y si ya estaba abierta. Esas no pueden tener nada que leer: o las cerró el registro, o les sobró algo de la
        respuesta anterior, que se leería como la de este paquete."""
        while True:
            try:
                found = self.free.pop()
            except IndexError:
                break
            if not found.sock.pending() and not select.select([found.sock], [], [], 0)[0]:
                found.sock.settimeout(KEPT)
                return found, True
            found.close()
        place = self.proxy or Proxy(self.host, 443, {})
        found = http.client.HTTPSConnection(place.host, place.port, context=self.context)
        found._create_connection = lambda address, *_: reach(address, clock)
        if self.proxy:
            found.set_tunnel(self.host, 443, self.proxy.headers)
        return found, False

    def fetch(self, name: str, clock: Clock, waiting: Waiting) -> Body:
        """El documento entero de ese paquete. Lo pide otro hilo: hay pasos que no se pueden cortar, como buscar la dirección de
        un nombre, y mientras tanto se llama a `waiting`. Si falla, porque se pasó el plazo o yarn se fue, no se lo espera."""
        found: List[object] = []

        def ask() -> None:
            try:
                found.append(self._ask(name, clock))
            except Exception as error:  # noqa: BLE001  (lo levanta quien espera)
                found.append(error)
        thread = threading.Thread(target=ask, daemon=True)
        thread.start()
        try:
            while not found:
                waiting()
                thread.join(LOOK)
        except Exception:
            clock.end = 0  # el otro hilo tampoco sigue
            raise
        if isinstance(found[0], Exception):
            raise found[0]
        return found[0]

    def _ask(self, name: str, clock: Clock) -> Body:
        """Se pide otra vez, por si es de un momento, lo que se corta, un 408 o un 5xx, y lo que no contesta una conexión que ya
        estaba abierta. yarn solo haría lo mismo."""
        for pause in (*PAUSES, None):
            connection, is_kept = self._connection(clock)
            body, reason, is_passing = Body(), "", True
            try:
                self._read(connection, name, body, clock)
                return body
            except Refused as error:
                reason, is_passing = error.reason, error.reason == "408" or error.reason[0] == "5"
            except socket.timeout:
                reason, is_passing = SILENT, is_kept
            except ssl.SSLCertVerificationError:
                reason, is_passing = CERTIFICATE, False
            except (OSError, http.client.HTTPException):
                reason = NETWORK
            finally:
                if reason:
                    connection.close()
                    body.file.close()
            if not is_passing or pause is None or clock.left() <= 0:
                raise Refused(reason)
            if reason in (NETWORK, SILENT):
                self.free.clear()
            time.sleep(pause)

    def lacks(self, name: str) -> Optional[bool]:
        """Si el registro dice que no existe, que es lo que contesta de uno privado. None si no se sabe."""
        clock = Clock()
        clock.heard = time.monotonic()
        connection, _ = self._connection(clock)
        try:
            connection.request("HEAD", path_of(name), headers=self.HEADERS)
            with connection.getresponse() as response:
                response.read()
        except (OSError, http.client.HTTPException):
            connection.close()
            return None
        if response.will_close:
            connection.close()
        else:
            self.free.append(connection)
        return {200: False, 404: True}.get(response.status)

    def _read(self, connection: http.client.HTTPSConnection, name: str, body: Body, clock: Clock) -> None:
        connection.request("GET", path_of(name), headers=self.HEADERS)
        with connection.getresponse() as response:
            if response.status != 200:  # tampoco se sigue a otro servidor
                raise Refused(MISSING if response.status == 404 else str(response.status))
            encoding = response.getheader("Content-Encoding", "identity")
            if encoding not in ("gzip", "identity"):
                raise Refused(ODD)
            body.is_gzip = encoding == "gzip"
            for piece in iter(lambda: response.read1(PIECE), b""):
                if clock.left() <= 0:
                    raise Refused(SILENT)
                clock.heard = time.monotonic()
                body.add(piece)
            if response.length:  # http.client no avisa que faltó una parte
                raise ConnectionError
        if response.will_close:
            connection.close()
        else:
            self.free.append(connection)


# --- El informe ---


class Report:
    """Una línea por cosa, con tabuladores: solo nombres, versiones, fechas y motivos con la forma de siempre.

        days     DÍAS                            la primera
        hidden   PAQUETE CUÁNTAS VERSIÓN FECHA…  se escondieron, y quedan otras. FECHA es «odd» si no se entienden
        none     PAQUETE CUÁNTAS VERSIÓN FECHA…  se escondieron todas
        missing  PAQUETE                         el registro respondió 404
        failed   PAQUETE MOTIVO
    """

    def __init__(self, path: str, days: int) -> None:
        try:
            self.file = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        except OSError as error:
            raise CannotStart(f"no se pudo crear el informe del filtro de yarn: {error.strerror}") from error
        self.left, self.lock = MAX_REPORT, threading.Lock()
        self.add("days", str(days))

    def add(self, kind: str, *fields: str) -> None:
        line = ("\t".join((kind, *fields)) + "\n").encode("ascii")
        with self.lock, contextlib.suppress(OSError):  # solo sirve para explicar: nada de lo que dice quita la espera
            if len(line) <= self.left - LAST_REPORT * (kind == "hidden"):
                self.left -= len(line)
                os.write(self.file, line)

    def add_hidden(self, name: str, choice: Choice) -> None:
        pairs = [text for pair in choice.noted for text in pair]
        self.add(NOTHING_OLD if choice.is_nothing_left else "hidden", name, str(choice.count), *pairs)


DAYS_LINE = re.compile(r"days\t([1-9]\d{0,2})", re.A)
HIDDEN_LINE = re.compile(rf"(hidden|none)\t({NAME})\t(\d{{1,6}})((?:\t{VERSION}\t(?:{DATE}|\?|{ODD}))+)", re.A)
CAUSE_LINE = re.compile(rf"(?:missing|failed)\t({NAME})(?:\t({'|'.join(FAILURES)}|[1-5]\d\d))?", re.A)


def when(date: str) -> str:
    """El día en que se publicó, en la hora de esta Mac. "" si no se sabe."""
    if not is_old(date, datetime.max):
        return ""
    moment = datetime.fromisoformat(date[:19]) - datetime(1970, 1, 1)
    day = time.localtime(moment.total_seconds())
    return f"{day.tm_mday} {MONTHS[day.tm_mon - 1]} {day.tm_year}"


class Noted(NamedTuple):
    """Lo que dice un informe."""

    days: int
    hidden: Dict[str, Tuple[Pairs, int]]
    causes: Dict[str, Tuple[str, str]]  # por qué falló cada paquete, y qué hacer
    missing: List[str]  # de esos, los que el registro no muestra


def noted_in(text: str) -> Noted:
    """Ese archivo lo pudo escribir cualquiera de los programas de la persona: lo que no tiene la forma exacta no cuenta. Falla
    con ValueError si no empieza como uno."""
    first, *lines = text.split("\n")
    found = DAYS_LINE.fullmatch(first)
    if not found:
        raise ValueError
    days, hidden, causes, missing = int(found[1]), {}, {}, []
    for line in lines:
        found = HIDDEN_LINE.fullmatch(line)
        cause = CAUSE_LINE.fullmatch(line)
        if found and len(found[2]) <= MAX_NAME:
            words = found[4].split("\t")[1:]
            pairs = [*zip(words[::2], words[1::2])]
            if any(len(version) > MAX_VERSION or not (date in ("?", ODD) or when(date)) for version, date in pairs):
                continue
            if found[1] == NOTHING_OLD:
                causes[found[2]] = _nothing_old(found[2], pairs, days)
            else:
                hidden.pop(found[2], None)  # las últimas que se pidieron van primero: ahí se detuvo yarn
                hidden[found[2]] = pairs, int(found[3])
        elif cause and len(cause[1]) <= MAX_NAME and line.startswith("missing") == (cause[2] is None):
            advice = FAILURES.get(cause[2], ("", "Repite la orden en unos minutos."))[1] if cause[2] else ""
            causes[cause[1]] = f"npm-guard: {sentence(cause[1], cause[2] or MISSING, days)}.", advice
            missing += [cause[1]] * (not cause[2])
    return Noted(days, hidden, causes, missing)


def explained(noted: Noted, private: Sequence[str] = ()) -> List[str]:
    """Lo que se le dice a la persona. De los `private` se habla aparte, y si los hay, ya se sabe por qué se detuvo yarn."""
    shown = [said for name, said in noted.causes.items() if name not in private][:MAX_CAUSES]
    if shown:
        return [said for said, _ in shown] + [*dict.fromkeys(advice for _, advice in shown if advice)]
    return _of_hidden(noted.hidden, noted.days) if noted.hidden and not private else []


def _nothing_old(name: str, pairs: Pairs, days: int) -> Tuple[str, str]:
    version, date = pairs[0]
    known = f"La {version} se publicó el {when(date)}" if when(date) else f"De la {version} no se sabe cuándo se publicó"
    return (f"npm-guard: {sentence(name, NOTHING_OLD, days)}. {known}.",
            f"Espera unos días. {WITHOUT_WAITING}" if any(when(date) for _, date in pairs) else TELL_OWNER)


def _of_hidden(hidden: Dict[str, Tuple[Pairs, int]], days: int) -> List[str]:
    lines, dates = [], {date for pairs, _ in hidden.values() for _, date in pairs}
    for name, (pairs, count) in list(hidden.items())[:-MAX_SHOWN - 1:-1]:
        firsts = {date == ODD: (version, date) for version, date in reversed(pairs)}  # la primera de cada clase
        said = [f"  {name} {version}, {_how_old(date)}" for version, date in map(firsts.get, sorted(firsts))]
        others = count - len(said)
        lines += [said[0] + f", y {others} más" * (others > 0), *said[1:]]
    if len(hidden) > MAX_SHOWN:
        left = len(hidden) - MAX_SHOWN
        lines.append(f"  y {f'otros {left} paquetes' if left > 1 else 'otro paquete'}")
    what = "las versiones que no se entienden"
    if dates != {ODD}:
        what = f"las versiones con menos de {days_text(days)}" + ", ni las que no se entienden" * (ODD in dates)
    advice = "Pide otra versión."
    if any(map(when, dates)):
        advice = "Pide una versión anterior o espera unos días."
    return [f"npm-guard: yarn no vio {what}. Si no encontró la que pide, es por eso:", *lines, advice]


def _how_old(date: str) -> str:
    if date == ODD:
        return "que no se entiende"
    return f"publicada el {when(date)}" if when(date) else "sin una fecha que se entienda"


def find_private(registry: str, cafile: str, names: Sequence[str]) -> Dict[str, Optional[bool]]:
    """De cada paquete, si el registro no lo muestra sin una contraseña. None si no se supo a tiempo."""
    found: Dict[str, Optional[bool]] = dict.fromkeys(names)
    with contextlib.suppress(CannotStart):
        source, waiting = Registry(registry, cafile), iter(names)

        def look() -> None:
            for name in waiting:
                found[name] = source.lacks(name)

        threads = [threading.Thread(target=look, daemon=True) for _ in range(AT_ONCE)]
        for thread in threads:
            thread.start()
        end = time.monotonic() + MAX_LOOKING
        for thread in threads:
            thread.join(max(0, end - time.monotonic()))
    return dict(found)


def about_private(names: Sequence[str], is_short: bool, is_cause: bool) -> List[str]:
    """Cómo seguir con los que el registro no muestra. Lo decide la persona: el proyecto puede nombrar lo que quiera, y con esa
    línea dejan de esperar todos los del mismo scope. Con `is_short` puede haber más, y con `is_cause` detuvieron a yarn."""
    shown, left = names[:MAX_SHOWN], len(names) - MAX_SHOWN
    listed = [*shown, *[f"{left} más"] * (left > 0)]
    what = " ni ".join(filter(None, (", ".join(listed[:-1]), listed[-1])))
    why = "O no existe, o es privado: con la espera, yarn lo pide" if len(names) == 1 else (
        "O no existen, o son privados: con la espera, yarn los pide")
    more = " Puede haber más: no se miraron todos." * is_short
    scopes = [*dict.fromkeys(name.partition("/")[0] for name in shown)]
    if len(scopes) == 1:
        advice = f"Si {'' if is_cause else 'yarn falló por eso y '}{scopes[0]} es de tu empresa, agrega esta línea a ~/.npmrc"
        which = f"de {scopes[0]}"
    else:
        advice = "Agrega" if is_cause else "Si yarn falló por eso, agrega"
        advice += " a ~/.npmrc solo las líneas que sean de tu empresa,"
        which = "que empiece así"
    return [f"npm-guard: el registro público no muestra {what}. {why} sin tu contraseña.{more}", f"{advice} y repite la orden:",
            *(f"  {scope}:registry={NPMJS}/" for scope in scopes),
            f"Desde entonces, con yarn 1 ningún paquete {which} espera, en ningún proyecto."]


def explain(path: str, registry: str = "", cafile: str = "", names: Sequence[str] = ()) -> int:
    """Por qué yarn pudo detenerse. `names` son los paquetes que pueden ser privados: si yarn se detuvo por otro, no se
    pregunta por ellos."""
    from own_list import Unusable, read_file  # noqa: PLC0415  (el filtro no lo lee)
    signal.signal(signal.SIGINT, signal.SIG_DFL)  # con Ctrl-C, Python escribiría un error
    try:
        noted = noted_in(read_file(path, MAX_REPORT)[0].decode("ascii", "replace"))
    except (OSError, ValueError, Unusable):
        print("npm-guard: no se pudo leer el informe del filtro de yarn, así que no se sabe si la espera tuvo que ver.",
              file=sys.stderr)
        return 3
    is_short = len(names) > MAX_NAMES
    private = [name for name in dict.fromkeys(noted.missing) if name in names or is_short and name.startswith("@")]
    lines = explained(noted, private)
    if names and (private or not noted.causes):
        found = find_private(registry, cafile, [name for name in names[:MAX_NAMES] if name not in private])
        hidden = [*private, *(name for name, is_missing in found.items() if is_missing)]
        if hidden:
            lines += about_private(hidden, is_short or None in found.values(), bool(private))
    if not lines:
        return 1
    print("\n".join(lines), file=sys.stderr)
    return 0


# --- Lo que contesta a yarn ---


class Filter(socketserver.ThreadingTCPServer):
    daemon_threads = True
    request_queue_size = 64

    def __init__(self, registry: Registry, report: Report, days: int, to_yarnpkg: bool) -> None:
        super().__init__(("127.0.0.1", 0), Handler)
        self.registry, self.report, self.days, self.to_yarnpkg = registry, report, days, to_yarnpkg
        self.host = f"127.0.0.1:{self.server_address[1]}"
        self.limit = datetime.utcnow().replace(microsecond=0) - timedelta(days=days)
        self.turns, self.readers = threading.Semaphore(AT_ONCE), threading.Semaphore(READ_AT_ONCE)

    def verify_request(self, request: socket.socket, client_address: object) -> bool:
        return threading.active_count() < MAX_OPEN

    def handle_error(self, request: socket.socket, client_address: object) -> None:
        """Sin escribir nada en la Terminal: la conexión se cierra, y yarn se detiene."""


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: Filter
    has_started = is_sending = False  # si ya se contestó algo, y si es el documento

    def setup(self) -> None:
        self.timeout = FIRST
        super().setup()

    def log_message(self, *args: object) -> None:
        pass

    def send_error(self, code: int, *_: object) -> None:
        """Un pedido que no es de yarn, o que http.server no entiende. Se cierra la conexión: lo que sigue puede ser parte de
        él. Con un código 5xx, yarn lo intentaría cinco veces."""
        self.has_started, self.close_connection = False, True
        status = 405 if code == 501 else code if code < 500 else 400
        self._refuse(status, "npm-guard: este registro solo contesta por un paquete")

    def do_GET(self) -> None:  # noqa: N802
        self.has_started, self.is_sending, self.last, self.clock = False, False, time.monotonic(), Clock()
        status, name = self._asked()
        if status == 302:
            self._send_to_registry(name)
            return
        if not name:
            self.send_error(status)
            return
        self.connection.settimeout(IDLE)
        try:
            self._answer(name)
        except Gone:
            self.close_connection = True
        except Exception as error:  # noqa: BLE001  (lo que sea que pase, a yarn no le llega un documento)
            reason = error.reason if isinstance(error, Refused) else ODD
            if reason == MISSING:
                self.server.report.add(MISSING, name)
            elif reason != NOTHING_OLD:
                self.server.report.add("failed", name, reason)
            if self.is_sending:  # ya tiene una parte: se corta sin el final
                raise
            self._refuse(404 if reason == MISSING else 403, f"npm-guard: {sentence(name, reason, self.server.days)}")

    do_HEAD = do_GET

    def _asked(self) -> Tuple[int, str]:
        """El paquete, o "" y con qué código se rechaza el pedido. Con 302, una descarga.

        Una página web también puede llamar a 127.0.0.1, con ese número o con un nombre suyo que lleve aquí: lo dice Host, o
        las que el navegador pone siempre. Un pedido con cuerpo puede llevar otro escrito adentro."""
        headers, name = self.headers, unquote(self.path[1:])
        if headers.get_all("Host") != [self.server.host] or any(
                one in headers for one in ("Origin", "Sec-Fetch-Site", "Sec-Fetch-Mode")):
            return 403, ""
        is_plain = headers.get("Content-Length", "0") == "0" and "Transfer-Encoding" not in headers and self.path[:1] == "/"
        if is_plain and len(name) <= 2 * MAX_NAME and IS_DOWNLOAD.fullmatch(name):
            return 302, name
        if not is_plain or len(name) > MAX_NAME or not IS_NAME.fullmatch(name):
            return 400, ""
        return 200, name

    def _is_npm(self) -> bool:
        return "npm-command" in self.headers

    def _send_to_registry(self, download: str) -> None:
        """yarn las pide al público. Aquí llegan las de un script que arma solo la dirección, y las de npm 12: solo descarga del
        registro que tiene puesto, que aquí es este, y cambia por él el de registry.npmjs.org. El archivo viene igual del
        público, y npm mira que tenga la huella que dice el documento."""
        self.send_response(302)
        self.send_header("Location", f"https://{self.server.registry.host}/{quote(download, safe='@/')}")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _answer(self, name: str) -> None:
        server = self.server
        with self._turn(server.turns, self._wait_registry):
            self.clock.heard = time.monotonic()
            body = server.registry.fetch(name, self.clock, self._wait_registry)
            with contextlib.closing(body.file), self._turn(server.readers, self._keep_waiting):
                to_yarnpkg = server.to_yarnpkg and not self._is_npm()
                choice = choose(Document(self._awake(body.pieces()), server.limit), to_yarnpkg)
                if choice.count:
                    server.report.add_hidden(name, choice)
                if choice.is_nothing_left:
                    raise Refused(NOTHING_OLD)
                self._write(200, b"")
                self.is_sending = True
                for piece in edited(body.pieces(), choice.edits):
                    self._write(200, piece)
                self._end()

    @contextlib.contextmanager
    def _turn(self, turns: threading.Semaphore, waiting: Waiting) -> Iterator[None]:
        while not turns.acquire(timeout=LOOK):
            waiting()
        try:
            yield
        finally:
            turns.release()

    def _awake(self, pieces: Iterable[bytes]) -> Iterator[bytes]:
        for piece in pieces:
            self._keep_waiting()
            yield piece

    def _wait_registry(self) -> None:
        self._keep_waiting()
        if self.clock.left() <= 0:
            raise Refused(SILENT)

    def _keep_waiting(self) -> None:
        """Un espacio antes de un JSON no es nada, y a yarn le dice que el documento sigue en camino. Si yarn ya cerró, Gone."""
        try:
            if select.select([self.connection], [], [], 0)[0] and not self.connection.recv(1, socket.MSG_PEEK):
                raise Gone
        except OSError as error:
            raise Gone from error
        if time.monotonic() - self.last > PATIENCE:
            self._write(200, b" ")
            self.last = time.monotonic()

    def _refuse(self, status: int, error: str) -> None:
        """yarn mira `error` antes que el código: si ya se había contestado 200, también se detiene."""
        with contextlib.suppress(Gone):
            self._write(status, json.dumps({"error": error}).encode())
            self._end()

    def _write(self, status: int, data: bytes) -> None:
        try:
            if not self.has_started:
                self.has_started = True
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Transfer-Encoding", "chunked")
                if self.close_connection:
                    self.send_header("Connection", "close")
                self.end_headers()
            if data and self.command != "HEAD":
                self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data))
        except OSError as error:
            raise Gone from error

    def _end(self) -> None:
        if self.command != "HEAD":
            try:
                self.wfile.write(b"0\r\n\r\n")
            except OSError as error:
                raise Gone from error


# --- El programa ---


def serve(days: int, registry: str, report: str, cafile: str) -> int:
    """Atiende hasta que se cierra su entrada o muere quien lo abrió. Lo segundo hace falta porque otro programa puede tener la
    otra punta de esa entrada."""
    parent = os.getppid()
    signal.signal(signal.SIGINT, signal.SIG_DFL)  # zsh puede abrirlo sin Ctrl-C, y Python escribiría un error
    try:
        if sys.stdin is None:  # con otro archivo en su lugar, nunca se cerraría
            raise CannotStart("el filtro de yarn se abrió sin una entrada, y no sabría cuándo terminar")
        source = Registry(registry, cafile)
        server = Filter(source, Report(report, days), days, registry == YARNPKG)
    except CannotStart as error:
        print(f"npm-guard: {error}", file=sys.stderr)
        return 3
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    print(server.server_address[1], flush=True)
    with contextlib.suppress(OSError):
        while os.getppid() == parent != 1 and thread.is_alive():
            if select.select([0], [], [], LOOK)[0] and not os.read(0, PIECE):
                break
    os._exit(0)  # sin esperar a los pedidos que quedan


def main(arguments: Sequence[str]) -> int:
    if len(arguments) == 2 and arguments[0] == "--explain":
        return explain(arguments[1])
    if len(arguments) > 4 and arguments[0] == "--private" and arguments[2] in (YARNPKG, NPMJS) and all(
            name[:1] == "@" and IS_NAME.fullmatch(name) for name in arguments[4:]):
        return explain(*arguments[1:4], arguments[4:])
    options = dict(zip(arguments[::2], arguments[1::2]))
    days, registry = options.pop("--days", ""), options.pop("--registry", "").rstrip("/")
    report, cafile = options.pop("--report", ""), options.pop("--cafile", "")
    is_right = len(arguments) % 2 == 0 and len(arguments) == 2 * len({*arguments[::2]}) and not options and report
    if not is_right or registry not in (YARNPKG, NPMJS) or not re.fullmatch("[1-9][0-9]{0,2}", days) or int(days) > MAX_DAYS:
        print(__doc__, file=sys.stderr)
        return 2
    return serve(int(days), registry, report, cafile)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
