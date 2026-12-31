"""Registro y estado: compara los hallazgos de cada revisión con los anteriores.

La carpeta de datos la puede modificar cualquier programa del usuario. Por eso lo que se
lee de ella se valida. Lo dañado cuenta como vacío y no detiene una revisión, pero la deja
incompleta: registra lo que puede y el estado no dice «Todo limpio» hasta que otra lo vea todo.

Archivos: events.jsonl (el registro), open.json (lo que sigue abierto, y las alertas que ya no se ven
y nadie revisó), status.json (lo que muestra el ícono y, en `unchecked`, las secciones que la última
revisión de cada una no pudo mirar) y reviewed.json (lo que la persona ya revisó y no avisa otra vez
si vuelve igual: los avisos y los cambios de red).

Sale con 1 si la clave no existe o el hallazgo cambió desde que se vio, 2 si el uso es
incorrecto y 3 si algo no se pudo leer o guardar, o si `accept` no puede aceptar el hallazgo.
"""
import contextlib
import functools
import getopt
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, List, NamedTuple, Optional, Set, Tuple

LIB = Path(__file__).resolve().parent
sys.path.insert(0, str(LIB))  # con -I, Python no busca en la carpeta del programa

from advice import CAN_BE_YOURS  # noqa: E402
from redact import redact  # noqa: E402
from store import FileTooLarge, Store, StoreError  # noqa: E402

USAGE = """Uso: events.py DATA ORDEN
  reconcile --sections 1,2,4 [--blocked 6,7] [--full] [--fda 0|1|unknown] [--browser-watch on|off]
                                                                              (hallazgos por stdin)
  add info|actualizacion TITLE DETAIL ACTION
  review KEY [DIGEST [ESTADO]] | accept KEY [DIGEST]   (con DIGEST y ESTADO, solo si no cambió)
  ack | pending | clear | export RUTA
  verdict EPOCH   (una palabra: cómo salió la revisión completa posterior a ese momento)
  baseline-saved   (lo abierto y ya revisado pudo pasar a la línea base, y no volver a encontrarse)"""

LOG = "events.jsonl"
OPEN = "open.json"
STATUS = "status.json"
REVIEWED = "reviewed.json"

LOG_MAX = 5 * 1024 * 1024
LOG_KEEP = 4 * 1024 * 1024
LOG_AGE = timedelta(days=90)
MAX_INPUT = 8 * 1024 * 1024
MAX_TEXT = 4000
MAX_RAW = 64 * 1024  # ocultar credenciales puede gastar 130 veces el tamaño del texto

TEST_SECTION = 0  # la alerta de prueba: siempre avisa y no cuenta como revisión
SECTIONS = set(range(1, 14))
BROWSER_SECTIONS = {5, 6, 7, 12}  # las que no se revisan cuando no se vigila el navegador
# La parte de navegador de la sección 2 son las opciones con que se abren los navegadores. Así la nombra checks.zsh.
BROWSER_FLAGS = "los navegadores abiertos"


def from_browsers(section: int, code: str, subject: str = "") -> bool:
    """Si es de los navegadores: las secciones 5, 6, 7 y 12, o la parte de navegador de la 2."""
    return section in BROWSER_SECTIONS or section == 2 and (
        code.endswith("_profile_debug") or subject == BROWSER_FLAGS
    )


# Un archivo que no se entiende se puede aceptar, para que uno viejo no impida terminar la instalación.
# Pero dañarlo no demuestra que lo que tenía ya no esté: mientras siga ahí, no se cierran las alertas de su sección.
DAMAGED = "damaged_browser_file"
# Una revisión que falló es `info`, pero no deja decir «Todo limpio».
FAILED = "check_failed"
# Que una alerta deje de verse no la resuelve: basta con desconectar la Mac. Espera hasta que alguien la revise.
ENDED = "Ya no se ve, y nadie la revisó: "
# Lo revisado que pasa a la línea base no se vuelve a encontrar, aunque siga ahí: decir que ya no está sería falso.
HIDDEN = "Ya no se avisa, porque lo aceptaste: "
# Avisos de una versión anterior que ninguna revisión vuelve a dar. Que no salgan no quiere decir que se arregló.
RETIRED = {"yarn_uncovered"}
CERT = "custom_trust_cert"
# Con la línea base solo se avisa de los que no están en ella. Sin poder leerla, de todos.
KEPT_IN_BASELINE = {CERT, "proxy_configured"}
CERT_LINE = re.compile(r"CERT (?P<who>[^\t]*)\t(?P<name>[^\t]*)\t(?P<hashes>[^\t]*)")  # su sujeto, como en la línea base
# Lo que decía una alerta sin revisar va al final del detalle de la que ocupó su lugar. Solo la última: quien cambia el
# valor a cada rato no puede llenar la ventana.
MAX_BEFORE = 1000
MORE_BEFORE = "\nAntes hubo otras: están en el registro."
SEVERITY = {"alerta": 0, "aviso": 1, "cambio": 2, "info": 3}
PLURALS = {"alerta": "alertas", "aviso": "avisos", "cambio": "cambios"}

Entries = Dict[str, Dict[str, Any]]


class UsageError(Exception):
    """La orden está mal escrita."""


class Refused(Exception):
    """La orden se entiende, pero no se puede cumplir."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


class Finding(NamedTuple):
    level: str
    section: int
    code: str
    subject: str
    title: str
    detail: str
    action: str


# --- Texto ---

TEMPORARY_PATH = re.compile(r"(?<![\w.~-])(?:/private)?/(?:tmp|var/folders)/[^\s\"']*")
PID = re.compile(r"\bpid[ :=]*\d+", re.I)
PORT = re.compile(r":\d{1,5}\b")


def normalize(text: str) -> str:
    """Quita lo que cambia en cada ejecución aunque el problema sea el mismo."""
    text = TEMPORARY_PATH.sub("/tmp/…", text)
    text = PID.sub("pid N", text)
    return PORT.sub(":PUERTO", text)


@functools.lru_cache(maxsize=None)  # de cada texto se pide varias veces, y es lo que más tarda
def safe_text(text: str) -> str:
    """El comienzo del texto, sin credenciales. Es lo único que se puede guardar o mostrar."""
    return redact(text[:MAX_RAW], cut=len(text) > MAX_RAW)


def visible(text: str) -> str:
    # Un carácter de control o invisible podría cambiar lo que se ve en la Terminal.
    return "".join(letter if letter.isprintable() or letter in "\n\u00a0" else "?" for letter in text)


def _hash(*parts: str) -> str:
    return hashlib.sha256("\0".join(parts).encode("utf-8", "replace")).hexdigest()[:16]


def key_of(section: int, code: str, subject: str) -> str:
    return _hash(str(section), code, normalize(subject))


def digest_of(level: str, title: str, detail: str) -> str:
    return _hash(level, normalize(title), normalize(detail))


# La única alerta que se recuerda. Un programa de desarrollo, como Proxyman, pone su proxy al abrirse y lo quita al cerrarse:
# el ícono se pondría rojo cada día por algo que la persona ya reconoció, y ella dejaría de mirarlo.
REMEMBERED = "network_changed"

# Un cambio se informa una sola vez, y una alerta que terminó no se vuelve a encontrar: si se pierde open.json, solo
# quedan en el registro.
PENDING_LOST = Finding(
    "cambio", 0, "pending_lost", OPEN,
    "Quizá falta una alerta o un cambio sin revisar",
    "La lista de lo que está sin revisar se dañó o no se pudo leer completa. Lo que siga ahí vuelve con la próxima "
    "revisión completa. No vuelven los cambios, que se informan una sola vez, ni una alerta que ya no se veía.\n"
    "Búscalos en el registro: son los eventos de tipo «alerta» y «cambio» anteriores a este.",
    "Abre el registro y mira las últimas alertas y los últimos cambios. Si no reconoces alguno, haz lo que dice su "
    "«Qué hacer». Si los reconoces todos, marca este aviso como revisado.",
)
LOST_KEY = key_of(PENDING_LOST.section, PENDING_LOST.code, PENDING_LOST.subject)


# --- Lectura de datos no confiables ---


def parse_object(text: str) -> Optional[Dict[str, Any]]:
    """None si no es un objeto JSON válido."""

    def parse_int(digits: str) -> Optional[int]:
        # Python 3.9 tarda minutos con un número de millones de cifras, y Swift no lee
        # los que pasan de 64 bits.
        return int(digits) if len(digits) < 19 else None

    try:
        value = json.loads(text, parse_int=parse_int)
    except (ValueError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


def parse_time(value: Any) -> Optional[datetime]:
    try:
        time = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return time if time.tzinfo else None


class Folder:
    """La carpeta de datos, con la lista de lo que no se pudo leer o guardar en ella."""

    def __init__(self, path: str) -> None:
        self.store = Store(path)
        self.problems: List[str] = []
        self.unread: Set[str] = set()  # los archivos que no se leyeron enteros
        self.missing: Set[str] = set()

    @contextlib.contextmanager
    def note_failure(self) -> Iterator[None]:
        """Si falla, lo anota y deja seguir con lo demás."""
        try:
            yield
        except (StoreError, OSError) as error:
            self.problems.append(str(error))

    def load(self, name: str) -> Dict[str, Any]:
        with self.note_failure():
            text = self.store.read(name)
            if text is None:
                self.missing.add(name)
                return {}
            value = parse_object(text)
            if value is not None:
                return value
            self.problems.append(f"{name}: está dañado")
        self.unread.add(name)
        return {}

    def load_items(self, name: str, parse: Callable[[str, Any], Any]) -> Dict[str, Any]:
        """Solo los elementos que `parse` reconoce; para los dañados devuelve None."""
        raw = self.load(name)
        items = {key: parse(key, value) for key, value in raw.items()}
        good = {key: item for key, item in items.items() if item is not None}
        if len(good) < len(raw):
            self.problems.append(f"{name}: tiene partes dañadas")
            self.unread.add(name)
        return good

    def read_log(self) -> str:
        """Vacío si no se pudo leer: eso lo anota quien escribe en él."""
        with contextlib.suppress(StoreError, OSError):
            return self.store.read(LOG) or ""
        return ""

    def save(self, name: str, value: Dict[str, Any]) -> None:
        """Escribe solo si cambió: la vigilancia pasa por aquí cada 10 s."""
        text = json.dumps(value, ensure_ascii=False) + "\n"
        with contextlib.suppress(StoreError, OSError):
            if self.store.read(name) == text:
                return
        with self.note_failure():
            self.store.write(name, text)


HASH = re.compile("[0-9a-f]{16}")  # lo que da _hash. La clave termina en una orden que alguien copia y pega
ENTRY_TYPES = {
    "id": str, "ts": str, "level": str, "section": int, "title": str, "detail": str, "action": str,
    "key": str, "state": str, "count": type(None), "until": type(None),
    "code": str, "digest": str, "reviewed": bool,
}


def parse_entry(key: str, raw: Any) -> Optional[Dict[str, Any]]:
    """La app pide lo mismo (OpenEvent, en Model.swift): lo que uno acepta, el otro lo muestra."""
    if not isinstance(raw, dict):
        return None
    entry = {name: raw.get(name) for name in ENTRY_TYPES}
    entry.update(count=None, until=None)
    valid = (
        all(type(entry[name]) is kind for name, kind in ENTRY_TYPES.items())
        and all(len(value) <= MAX_TEXT for value in entry.values() if isinstance(value, str))
        and entry["key"] == key
        and all(HASH.fullmatch(entry[name]) for name in ("key", "digest"))
        and 0 < len(entry["id"]) <= 64
        and entry["title"]
        and entry["level"] in SEVERITY
        and (entry["state"] in ("open", "point") or entry["state"] == "resolved" and is_waiting_alert(entry))
        and parse_time(entry["ts"])
    )
    # `before` es el final de `detail`. La app no lo lee, y si no coincide no sirve: no es un daño que haya que avisar.
    before = raw.get("before")
    if valid and isinstance(before, str) and before and entry["detail"].endswith(before):
        entry["before"] = before
    if raw.get("baselined") is True:
        entry["baselined"] = True
    return entry if valid else None


def own_title(entry: Dict[str, Any]) -> str:
    """El título sin lo que se le puso cuando dejó de verse."""
    return entry["title"][len(ENDED):] if entry["state"] == "resolved" else entry["title"]


def own_detail(entry: Dict[str, Any]) -> str:
    """El detalle sin lo que decía antes."""
    return entry["detail"][:len(entry["detail"]) - len(entry.get("before", ""))]


def is_waiting_alert(entry: Dict[str, Any]) -> bool:
    return entry["level"] == "alerta" and not entry["reviewed"]


def is_remembered(level: str, code: str) -> bool:
    return level == "aviso" or level == "alerta" and code == REMEMBERED


def can_be_yours(entry: Dict[str, Any]) -> bool:
    return entry["action"].startswith(CAN_BE_YOURS)


def load_open(folder: Folder, status: Dict[str, Any]) -> Entries:
    entries = folder.load_items(OPEN, parse_entry)
    if OPEN in folder.missing and status.get("unreviewed") not in (None, 0):
        folder.problems.append(f"{OPEN}: no está, y había algo sin revisar")
        folder.unread.add(OPEN)
    return entries


def load_reviewed(folder: Folder) -> Dict[str, str]:
    def parse(key: str, digest: Any) -> Optional[str]:
        return digest if isinstance(digest, str) and HASH.fullmatch(key) and HASH.fullmatch(digest) else None

    return folder.load_items(REVIEWED, parse)


def has_baseline(store: Store) -> bool:
    try:
        return store.read("baseline.txt") is not None
    except FileTooLarge:  # hay una, y las revisiones que la usan ya dicen que no la pueden leer
        return True
    except (StoreError, OSError):
        return False


def read_version() -> Optional[str]:
    # Instalado está junto a lib/; en el repositorio, una carpeta más arriba.
    for folder in (LIB.parent, LIB.parent.parent):
        with contextlib.suppress(OSError):
            return (folder / "VERSION").read_text().strip()
    return None


# --- Eventos y registro ---


def local_time() -> datetime:
    return datetime.now().astimezone()


def iso(time: datetime) -> str:
    return time.isoformat(timespec="seconds")


def state_of(level: str) -> str:
    return "point" if level == "cambio" else "open"


def new_event(
    now: datetime, level: str, title: str, detail: Optional[str] = None, action: Optional[str] = None,
    section: Optional[int] = None, key: Optional[str] = None, state: str = "point",
) -> Dict[str, Any]:
    return {
        "id": os.urandom(8).hex(), "ts": iso(now), "level": level, "section": section, "title": title,
        "detail": detail, "action": action, "key": key, "state": state, "count": None, "until": None,
    }


def to_line(event: Dict[str, Any]) -> str:
    return json.dumps(event, ensure_ascii=False) + "\n"


def clean_event(previous: Optional[Dict[str, Any]], now: datetime) -> Dict[str, Any]:
    """El grupo de revisiones limpias, con una más. Sin `previous` empieza uno nuevo."""
    count = previous["count"] + 1 if previous else 1
    start = parse_time(previous["ts"]) if previous else now
    checks = "1 revisión completa" if count == 1 else f"{count} revisiones completas"
    event = new_event(start, "limpio", f"{checks} desde las {start:%H:%M}")
    event.update(count=count, until=iso(now))
    if previous:
        event["id"] = previous["id"]
    return event


def current_clean_group(last_line: str, now: datetime) -> Optional[Dict[str, Any]]:
    event = parse_object(last_line) or {}
    start = parse_time(event.get("ts"))
    count = event.get("count")
    if (
        event.get("level") == "limpio"
        and start and start.date() == now.date()
        and isinstance(count, int) and count > 0
        and isinstance(event.get("id"), str)
    ):
        return event
    return None


def trim_log(text: str, now: datetime) -> str:
    data = text.encode("utf-8", "replace")
    if len(data) > LOG_MAX:
        data = data[-LOG_KEEP:]
        text = data[data.index(b"\n") + 1:].decode("utf-8", "replace")
    # Busca el primer evento reciente sin interpretar cada línea: con un archivo lleno de
    # basura tardaría demasiado.
    for match in re.finditer(r'"ts"\s*:\s*"([^"\n]*)"', text):
        time = parse_time(match[1])
        if time and time >= now - LOG_AGE:
            return text[text.rfind("\n", 0, match.start()) + 1:]
    return ""


def last_logged(log: str, key: str) -> Dict[str, Any]:
    """Lo último que dice el registro sobre esa clave. Vacío si no dice nada, o si no se entiende."""
    position = log.rfind(f'"key": "{key}"')
    if position < 0:
        return {}
    return parse_object(log[log.rfind("\n", 0, position) + 1:].split("\n", 1)[0]) or {}


def is_last_logged(log: str, event: Dict[str, Any]) -> bool:
    """Si lo último que dice el registro sobre esa clave es lo mismo."""
    # Un cambio se compara tal cual: otra ruta u otro puerto es otro cambio.
    comparable = str if event["state"] == "point" else normalize
    last = last_logged(log, event["key"])
    return all(
        comparable(str(last.get(name))) == comparable(event[name]) for name in ("state", "level", "title", "detail")
    )


def update_log(
    store: Store, events: List[Dict[str, Any]], now: datetime, clean: bool = False, only_new: bool = False
) -> None:
    """Agrega los eventos y, con `clean`, cuenta una revisión limpia más.

    `only_new` omite los repetidos: si open.json no se puede guardar, cada revisión los ve por primera vez.
    """
    try:
        old = store.read(LOG) or ""
    except FileTooLarge:  # no se puede ni leer para recortarlo
        store.write(LOG, "")
        old = ""
        events = [new_event(now, "info", "El registro era demasiado grande y se empezó de nuevo"), *events]
    if only_new:
        events = [event for event in events if not is_last_logged(old, event)]
    kept = old
    if clean:
        last_line = old.rstrip("\n").rfind("\n") + 1
        previous = current_clean_group(old[last_line:], now)
        if previous:
            kept = old[:last_line]
        events = [*events, clean_event(previous, now)]
    if kept and not kept.endswith("\n"):  # una línea a medio escribir dañaría la siguiente
        kept += "\n"
    new = trim_log(kept + "".join(map(to_line, events)), now)
    if new.startswith(old):
        store.append(LOG, new[len(old):])
    else:
        store.write(LOG, new)


# --- Estado ---


def pending_entries(entries: Entries) -> List[Dict[str, Any]]:
    waiting = [entry for entry in entries.values() if not entry["reviewed"] and entry["level"] != "info"]
    return sorted(waiting, key=lambda entry: SEVERITY[entry["level"]])


def is_incomplete(folder: Folder, status: Dict[str, Any]) -> bool:
    """Si la revisión anterior quedó incompleta, o no se sabe."""
    return STATUS in folder.unread or status.get("incomplete", False) is not False


def unchecked_sections(folder: Folder, status: Dict[str, Any]) -> Set[int]:
    """Las que no se pudieron mirar la última vez que tocaba. Si no se sabe, todas. Model.swift hace lo mismo."""
    if OPEN in folder.unread | folder.missing:  # se perdió lo que habían encontrado
        return SECTIONS
    sections = status.get("unchecked")
    if not isinstance(sections, list) or not all(type(one) is int and one in SECTIONS for one in sections):
        return SECTIONS
    return set(sections)


def count_reviewed_alerts(entries: Entries) -> int:
    return sum(entry["level"] == "alerta" and entry["reviewed"] for entry in entries.values())


def summarize(store: Store, entries: Entries, status: Dict[str, Any], held: bool) -> Tuple[str, str]:
    """El estado y su mensaje. Con `held` sigue en rojo aunque no haya alertas a la vista."""
    levels = [entry["level"] for entry in pending_entries(entries)]
    counts = [(level, levels.count(level)) for level in PLURALS if level in levels]
    parts = [f"{count} {level if count == 1 else PLURALS[level]}" for level, count in counts]
    message = " y ".join(", ".join(parts).rsplit(", ", 1)) + " sin revisar"
    if "alerta" in levels:
        return "alert", message
    if held:
        return "alert", "Falta confirmar si una alerta sigue abierta"
    if not has_baseline(store):
        return "setup", "Falta terminar la instalación"
    if levels:
        return "change", message
    if status["incomplete"]:
        return "change", "Una revisión quedó incompleta"
    # Desde aquí, Model.swift dice lo mismo. Él además mira si la última completa es reciente y si una fila está en duda.
    reviewed = count_reviewed_alerts(entries)
    if reviewed:
        alerts = "sigue abierta 1 alerta" if reviewed == 1 else f"siguen abiertas {reviewed} alertas"
        return "ok", f"Nada nuevo: {alerts} que ya revisaste"
    if status["unchecked"]:  # marcar el aviso no hace que se haya podido mirar
        return "ok", "Nada nuevo: hay partes que no se pudieron revisar"
    return "ok", "Todo limpio"


def update_status(folder: Folder, old: Dict[str, Any], entries: Entries, **fresh: Any) -> None:
    """Recalcula el estado a partir del anterior. Lo que no venga en `fresh` se conserva."""
    if folder.problems:
        fresh.pop("full_ts", None)
        fresh["incomplete"] = True
    status = {
        "state": None,
        "ts": old.get("ts") if parse_time(old.get("ts")) else None,
        "full_ts": old.get("full_ts") if parse_time(old.get("full_ts")) else None,
        "message": None,
        "unreviewed": len(pending_entries(entries)),
        "fda": old.get("fda") if isinstance(old.get("fda"), bool) else None,
        "version": read_version(),
        "incomplete": is_incomplete(folder, old),
        "unchecked": sorted(unchecked_sections(folder, old)),
        **fresh,
    }
    # Una revisión incompleta no demuestra que la alerta se haya cerrado. Y si se perdió lo abierto, ninguna: la que
    # terminó sin que nadie la revisara no vuelve a aparecer.
    unsure = bool(folder.problems) or LOST_KEY in entries
    held = unsure and old.get("state") == "alert"
    status["state"], status["message"] = summarize(folder.store, entries, status, held)
    folder.save(STATUS, status)


def mark_reviewed(folder: Folder, status: Dict[str, Any], entries: Entries, keys: Iterable[str]) -> None:
    reviewed = load_reviewed(folder)
    for key in keys:
        entry = entries[key]
        if entry["level"] == "cambio" or entry["state"] == "resolved":  # ya pasó: no hay nada que siga abierto
            del entries[key]
            continue
        entry["reviewed"] = True
        # La marca de las demás alertas dura lo que dure la alerta: si se va y vuelve, avisa otra vez.
        if is_remembered(entry["level"], entry["code"]):
            reviewed[key] = entry["digest"]
    if LOST_KEY not in entries:  # lo decidió la persona: el rojo se puede apagar
        status.pop("state", None)
    folder.save(REVIEWED, reviewed)
    folder.save(OPEN, entries)
    update_status(folder, status, entries)


# --- Revisión ---


def parse_findings(data: bytes) -> Tuple[List[Finding], bool]:
    """Los hallazgos válidos, y si se entendió toda la entrada."""
    *fields, rest = data.decode("utf-8", "replace").split("\0")
    findings = []
    complete = not rest
    position = 0
    while position < len(fields):
        level, section, *texts = fields[position:position + 7] + [""] * 2
        if position + 7 <= len(fields) and level in SEVERITY and re.fullmatch("[0-9]{1,3}", section):
            findings.append(Finding(level, int(section), *texts[:5]))
            position += 7
        else:  # avanza campo por campo hasta encontrar dónde empieza el siguiente
            complete = False
            position += 1
    return findings, complete


def compared_detail(finding: Finding) -> str:
    """El detalle que cuenta para saber si algo cambió desde que la persona lo revisó.

    El de un certificado cambió en la 1.2.0: dice además cuándo se creó, y a veces eso no se puede leer. Se sigue comparando
    lo que decía antes, que sale entero del sujeto: así, lo que ya se revisó no vuelve a salir sin que cambie el certificado.
    Y el programa auxiliar de Arc y de Dia, que ahora se nombra como ellos, antes era «Browser», como su sujeto.
    """
    if finding.code.endswith("_profile_debug") and finding.subject == "Browser":
        _, pid, rest = finding.detail.partition(" (pid ")
        return finding.subject + pid + rest if pid else finding.detail
    line = CERT_LINE.match(finding.subject) if finding.code == CERT else None
    if not line:
        return finding.detail
    return (f"«{line['name']}», agregado como {line['who']}. Huella SHA-256: {line['hashes'] or 'desconocida'}. "
            "Con un certificado así se pueden leer y falsificar sitios seguros.")


def content_digest(finding: Finding) -> str:
    if finding.level == "cambio":
        # Tal como llegó: al ocultar o normalizar, dos cambios distintos parecerían el mismo.
        return _hash(finding.title, finding.detail)
    detail = compared_detail(finding)
    digest = digest_of(finding.level, safe_text(finding.title), safe_text(detail))
    # Lo que `safe_text` corta también cuenta: un cambio ahí tiene que avisar.
    rest = [
        normalize(text[start:start + MAX_RAW])
        for text in (finding.title, detail) for start in range(MAX_RAW, len(text), MAX_RAW)
    ]
    return _hash(digest, *rest) if rest else digest


def entry_digest(finding: Finding, event_id: str) -> str:
    digest = content_digest(finding)
    # Un cambio o una prueba igual a otra anterior tiene que avisar de nuevo.
    unique = finding.level == "cambio" or finding.section == TEST_SECTION
    return _hash(digest, event_id) if unique else digest


def group_by_key(findings: Iterable[Finding]) -> Dict[str, Finding]:
    """Deja un hallazgo por clave: el más grave.

    Si varios empatan, junta sus detalles: uno ya revisado no debe tapar a otro nuevo.
    """
    groups: Dict[str, Dict[str, Finding]] = {}
    for finding in findings:
        group = groups.setdefault(key_of(finding.section, finding.code, finding.subject), {})
        group.setdefault(content_digest(finding), finding)
    result = {}
    for key, group in groups.items():
        worst = min(group.values(), key=lambda finding: SEVERITY[finding.level])
        # En orden de digest, para que el mismo conjunto dé siempre el mismo texto.
        tied = [group[digest] for digest in sorted(group) if group[digest].level == worst.level]
        result[key] = tied[0]._replace(detail="\n".join(finding.detail for finding in tied))
    return result


def leave_known_out(
    found: Dict[str, Finding], entries: Entries, reviewed: Dict[str, str], read_log: Callable[[], str]
) -> Dict[str, Finding]:
    """Sin lo que la persona ya revisó y ya no estaba abierto, si es de lo que guarda la línea base y no se pudo leer.

    No es nuevo, y cuando se pueda leer no se va a encontrar: el registro diría que ya no está.
    """
    unread = {finding.section for finding in found.values()
              if (finding.code, finding.subject) == ("blocked", "la línea base")}  # así lo dice checks.zsh
    known = {
        key for key, finding in found.items()
        if finding.section in unread and finding.code in KEPT_IN_BASELINE and key not in entries
        and reviewed.get(key) == content_digest(finding)
    }
    # La clave de un certificado tiene su huella. La de un proxy es siempre la misma, y para el digest otro puerto también: solo
    # es el que ya conoce si el registro termina diciendo exactamente eso.
    log = read_log() if any(found[key].code != CERT for key in known) else ""
    return {
        key: finding for key, finding in found.items()
        if key not in known
        or finding.code != CERT and last_logged(log, key).get("detail") != safe_text(finding.detail)[:MAX_TEXT]
    }


def before_text(title: str, detail: str, more: bool = False) -> str:
    end = MORE_BEFORE if more else ""
    text = f"\n\nAntes: {title[:200]}\n{detail}"
    room = MAX_BEFORE - len(end)
    return (text if len(text) <= room else text[:room - 1] + "…") + end


def said_before(current: Dict[str, Any], title: str, detail: str, digest: str, reviewed: Optional[str]) -> str:
    """Lo que hay que agregar al detalle de lo que ocupa el lugar de `current`, para no perder una alerta sin revisar."""
    before = current.get("before", "")
    if digest == current["digest"]:
        return before
    if not is_waiting_alert(current) or current["section"] == TEST_SECTION:
        return ""
    if is_remembered(current["level"], current["code"]) and reviewed == current["digest"]:
        return before  # esa la persona ya la conoce: la que falta decir es la de antes
    # Si la que se deja de decir es la misma que se ve ahora, no se pierde nada.
    lost = before and normalize(before) != normalize(before_text(title, detail))
    return before_text(own_title(current), own_detail(current), bool(lost))


def open_finding(
    entries: Entries, key: str, finding: Finding, reviewed: Dict[str, str], now: datetime
) -> Optional[Dict[str, Any]]:
    """Abre la entrada o la pone al día. Devuelve el evento, o None si el problema es el mismo."""
    current = entries.get(key)
    same = (
        current is not None and finding.section != TEST_SECTION and current["state"] != "resolved"
        and current["digest"] == entry_digest(finding, current["id"])
    )
    title, detail, action = (
        text[:MAX_TEXT] for text in (safe_text(finding.title), safe_text(finding.detail), finding.action)
    )
    event = new_event(now, finding.level, title, detail, action, finding.section, key, state_of(finding.level))
    if same:
        event.update(id=current["id"], ts=current["ts"])
    digest = entry_digest(finding, event["id"])
    # info nunca avisa. Una alerta sin revisar no se apaga porque vuelva en su lugar algo que se recuerda.
    known = is_remembered(finding.level, finding.code) and reviewed.get(key) == digest
    silent = finding.level == "info" or known and not (current and is_waiting_alert(current))
    entry = {
        **event,
        "code": finding.code[:MAX_TEXT],
        "digest": digest,
        "reviewed": current["reviewed"] if same else silent,
    }
    if same and current.get("baselined"):
        entry["baselined"] = True
    if current and current["level"] == "cambio":  # sigue sin revisar: no se pierde lo que decía
        if same:
            entry["detail"] = current["detail"]
        else:
            before = f"\n\nAntes: {current['title']}\n{current['detail']}"
            before = before[:max(MAX_TEXT // 2, MAX_TEXT - len(detail))]
            entry["detail"] = detail[:MAX_TEXT - len(before)] + before
    elif current:
        before = said_before(current, title, detail, digest, reviewed.get(key))
        if before:
            entry.update(detail=detail[:MAX_TEXT - len(before)] + before, before=before)
    entries[key] = entry
    return None if same else event


def unsaved_change(log: str, entry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """La alerta que nadie revisó y que solo está en el registro, porque cambió cuando open.json no se podía guardar.

    `entry` es la de antes, que alguien sí revisó. None si el registro no dice otra cosa.
    """
    key = entry["key"]
    last = last_logged(log, key)
    if last.get("id") == entry["id"]:  # es la misma, aunque su texto se haya cortado en otro lugar
        return None
    fields = {name: last.get(name) for name in ("id", "ts", "level", "title", "detail", "state")}
    if last.get("state") == "resolved":  # al terminar no se escribe qué hacer: lo dice el evento anterior
        last = last_logged(log[:log.rfind(f'"key": "{key}"')], key)
    change = parse_entry(key, {**entry, **fields, "action": last.get("action") or entry["action"], "reviewed": False})
    if not change or change["level"] != "alerta":
        return None
    digest = digest_of("alerta", own_title(change), change["detail"])
    if change["state"] == "resolved":
        is_other = change["title"].startswith(ENDED)
    else:
        room = MAX_TEXT - len(entry.get("before", ""))  # lo que decía antes pudo cortar el detalle de la revisada
        said = [change["level"], normalize(change["title"]), normalize(change["detail"][:room])]
        is_other = digest != entry["digest"] and said != [
            entry["level"], normalize(entry["title"]), normalize(own_detail(entry))]
    return {**change, "digest": digest} if is_other else None


def close_missing(
    entries: Entries, found: Dict[str, Finding], checked: Set[int], now: datetime, read_log: Callable[[], str],
    keep: Set[str],
) -> List[Dict[str, Any]]:
    """Cierra lo que ya no aparece en las secciones que sí se pudieron revisar.

    Una alerta que nadie revisó sigue en la lista, con el estado `resolved`. La de prueba no.
    Lo que se volvió a encontrar no estaba en la línea base: pierde la marca de `baseline_saved`.
    `keep` son las claves que no se cierran aunque no aparezcan: las de los navegadores cuando no se vigilan.
    """
    damaged = {finding.section for finding in found.values() if finding.code == DAMAGED}
    gone = [
        key for key, entry in entries.items()
        if key not in found and key not in keep and entry["section"] in checked
        and entry["level"] != "cambio" and entry["state"] != "resolved"
        and not (entry["level"] == "alerta" and entry["section"] in damaged)
    ]
    events = []
    log = read_log() if any(entries[key]["reviewed"] for key in gone) else ""
    for key in gone:
        entry = entries.pop(key)
        if entry["reviewed"]:
            entry = unsaved_change(log, entry) or entry
            if entry["state"] == "resolved":  # el registro ya dice que terminó
                entries[key] = entry
                continue
        waits = is_waiting_alert(entry) and entry["section"] != TEST_SECTION
        hidden = entry.get("baselined") or entry["reviewed"] and entry["code"] in RETIRED
        start = ENDED if waits else HIDDEN if hidden else "Ya no está: "
        title = (start + entry["title"])[:MAX_TEXT]
        event = new_event(now, entry["level"], title, own_detail(entry), None, entry["section"], key, "resolved")
        events.append(event)
        if waits:
            entries[key] = {**entry, **event, "detail": entry["detail"], "action": entry["action"]}
    for key in found:
        if entries[key]["section"] in checked:
            entries[key].pop("baselined", None)
    return events


def reconcile_options(args: List[str]) -> Tuple[Set[int], Set[int], bool, Dict[str, Optional[bool]], bool]:
    """Las secciones, las que no se vieron, si es completa, lo que se sabe del permiso y si se vigila el navegador."""
    answers = {"0": False, "1": True, "unknown": None}
    watches = {"on": True, "off": False}

    def sections(text: str) -> Set[int]:
        return {int(number) for number in text.split(",") if number}

    try:
        pairs, extra = getopt.getopt(args, "", ["sections=", "blocked=", "full", "fda=", "browser-watch="])
        options = dict(pairs)
        if extra:
            raise UsageError
        fda = {"fda": answers[options["--fda"]]} if "--fda" in options else {}
        browsers_watched = watches[options.get("--browser-watch", "on")]
        return sections(options["--sections"]), sections(options.get("--blocked", "")), "--full" in options, fda, \
            browsers_watched
    except (getopt.GetoptError, KeyError, ValueError) as error:
        raise UsageError from error


def reconcile(folder: Folder, *args: str) -> None:
    sections, blocked, full, fda, browsers_watched = reconcile_options(list(args))
    if not browsers_watched:  # sin vigilar el navegador, sus secciones no se revisan ni se esperan
        sections -= BROWSER_SECTIONS
        blocked -= BROWSER_SECTIONS
    # Se lee antes de tomar el turno: las revisiones pueden tardar.
    data = sys.stdin.buffer.read(MAX_INPUT + 1)
    findings, understood = parse_findings(data[:MAX_INPUT])
    if not browsers_watched:
        findings = [
            finding for finding in findings if not from_browsers(finding.section, finding.code, finding.subject)
        ]
    real = bool(sections - {TEST_SECTION})  # la prueba no demuestra que la vigilancia esté viva
    full = full and real
    failed = any(finding.code == FAILED for finding in findings)
    whole = full and not blocked and not failed
    # La alerta de prueba la cierra cualquier revisión completa.
    checked = (sections | ({TEST_SECTION} if full else set())) - blocked
    if not understood or len(data) > MAX_INPUT:
        folder.problems.append("parte de los hallazgos no se entendió; no se cierra ninguno")
        checked = set()
    now = local_time()
    fresh: Dict[str, Any] = {**fda}
    if real:
        fresh["ts"] = iso(now)
    if full:
        fresh["full_ts"] = iso(now)
    if whole or failed:
        fresh["incomplete"] = failed

    found = group_by_key(findings)  # sin el turno: con textos hechos a propósito puede tardar segundos
    with folder.store.lock():
        status = folder.load(STATUS)
        entries = load_open(folder, status)
        if OPEN in folder.unread and LOST_KEY not in entries:
            found[LOST_KEY] = PENDING_LOST
        if not browsers_watched:
            # El aviso de permiso de un navegador deja de contar al apagar la vigilancia. Lo encontrado sigue abierto.
            browser_blocked = key_of(2, "blocked", BROWSER_FLAGS)
            for key in [key for key, entry in entries.items()
                        if entry["code"] == "blocked"
                        and (entry["section"] in BROWSER_SECTIONS or key == browser_blocked)]:
                del entries[key]
        reviewed = load_reviewed(folder)
        found = leave_known_out(found, entries, reviewed, folder.read_log)
        opened = [open_finding(entries, key, finding, reviewed, now) for key, finding in found.items()]
        events = [event for event in opened if event]
        kept = set() if browsers_watched else {
            key for key, entry in entries.items() if from_browsers(entry["section"], entry["code"])
        }
        events += close_missing(entries, found, checked, now, folder.read_log, kept)
        # Cada archivo por separado: que falle uno no debe esconder la alerta en los demás.
        folder.save(REVIEWED, reviewed)
        # El registro va antes que open.json: si el proceso muere en medio, el evento se repite, no se pierde.
        if events:
            with folder.note_failure():
                update_log(folder.store, events, now, only_new=is_incomplete(folder, status))
        folder.save(OPEN, entries)
        if whole and not folder.problems and not pending_entries(entries) and not count_reviewed_alerts(entries):
            with folder.note_failure():
                update_log(folder.store, [], now, clean=True)
        # Si algo no se pudo leer o guardar, lo que se encontró puede no estar en ninguna parte.
        looked_at = set() if folder.problems else checked
        unchecked = (unchecked_sections(folder, status) | sections & SECTIONS) - looked_at
        if not browsers_watched:  # sin vigilar el navegador, esas secciones no se esperan revisar
            unchecked -= BROWSER_SECTIONS
        fresh["unchecked"] = sorted(unchecked)
        update_status(folder, status, entries, **fresh)


# --- Las demás órdenes ---


def log_event(store: Store, level: str, title: str, detail: str, action: str) -> None:
    """Agrega un evento suelto. Quien la llama ya tiene el turno."""
    texts = [text[:MAX_TEXT] for text in (safe_text(title), safe_text(detail), action)]
    now = local_time()
    update_log(store, [new_event(now, level, *texts)], now)


def add(folder: Folder, level: str, title: str, detail: str, action: str) -> None:
    if level not in ("info", "actualizacion"):
        raise UsageError
    with folder.store.lock():
        log_event(folder.store, level, title, detail, action)


def load_for_person(folder: Folder) -> Tuple[Dict[str, Any], Entries]:
    """El estado y lo abierto. Si falta algo no deja seguir: guardar taparía la pérdida antes de avisarla."""
    status = folder.load(STATUS)
    entries = load_open(folder, status)
    if OPEN in folder.unread:
        raise Refused(3, "no se pudo leer todo lo que está sin revisar; no se cambió nada")
    return status, entries


def require_seen(entries: Entries, key: str, digest: Optional[str], state: Optional[str] = None) -> None:
    """La clave tiene que seguir abierta y, con `digest` y `state`, estar como la vio la persona."""
    if key not in entries:
        raise Refused(1, f"no hay ningún hallazgo abierto con la clave {key!r}")
    # Una alerta que dejó de verse y volvió dice lo mismo, pero no es la que se está revisando.
    if digest not in (None, entries[key]["digest"]) or state not in (None, entries[key]["state"]):
        raise Refused(1, "el hallazgo cambió desde que lo viste; no se marcó nada")


def log_notes(store: Store, title: str, entries: List[Dict[str, Any]]) -> None:
    """Anota en la historia de cada hallazgo lo que hizo la persona. Va antes de marcarlo: sin registro, no se marca nada."""
    now = local_time()
    notes = [new_event(now, "info", title, own_title(entry), None, entry["section"], entry["key"]) for entry in entries]
    if notes:
        update_log(store, notes, now)


def review_entries(folder: Folder, status: Dict[str, Any], entries: Entries, keys: List[str]) -> None:
    log_notes(folder.store, "Marcado como revisado", [entries[key] for key in keys if not entries[key]["reviewed"]])
    mark_reviewed(folder, status, entries, keys)


def review(folder: Folder, key: str, digest: Optional[str] = None, state: Optional[str] = None) -> None:
    with folder.store.lock():
        status, entries = load_for_person(folder)
        require_seen(entries, key, digest, state)
        review_entries(folder, status, entries, [key])


def accept(folder: Folder, key: str, digest: Optional[str] = None) -> None:
    with folder.store.lock():
        status, entries = load_for_person(folder)
        entry = entries.get(key)
        if entry and (entry["level"] != "aviso" or entry["code"] == "blocked"):
            raise Refused(3, "solo se aceptan avisos, y nunca la falta de un permiso")
        require_seen(entries, key, digest)
        log_notes(folder.store, "Aceptado al instalar", [entries[key]])
        mark_reviewed(folder, status, entries, [key])


def ack(folder: Folder) -> None:
    with folder.store.lock():
        status, entries = load_for_person(folder)
        review_entries(folder, status, entries, [key for key, entry in entries.items() if entry["level"] == "cambio"])


def baseline_saved(folder: Folder) -> None:
    """Marca lo abierto y ya revisado. La marca vale para la próxima revisión de su sección: si no aparece, sigue ahí.

    También recalcula el estado: con la línea base, la instalación ya terminó, y la persona lo está esperando.
    """
    with folder.store.lock():
        status, entries = load_for_person(folder)
        for entry in entries.values():
            if entry["reviewed"] and entry["level"] in ("alerta", "aviso"):
                entry["baselined"] = True
        folder.save(OPEN, entries)
        update_status(folder, status, entries)


def pending(folder: Folder) -> None:
    with folder.store.lock():
        waiting = pending_entries(load_open(folder, folder.load(STATUS)))
    shown = [
        {name: visible(value) if isinstance(value, str) else value for name, value in entry.items() if name != "before"}
        for entry in waiting
    ]
    text = json.dumps(shown, ensure_ascii=False, indent=2) + "\n"
    sys.stdout.buffer.write(text.encode("utf-8", "replace"))
    sys.stdout.buffer.flush()


def verdict(folder: Folder, since: str) -> None:
    """Imprime waiting (todavía no hay una revisión completa posterior), alert, incomplete, warning o clean."""
    if not re.fullmatch("[0-9]{1,12}", since):
        raise UsageError
    with folder.store.lock():
        status = folder.load(STATUS)
        entries = load_open(folder, status)
    checked = parse_time(status.get("full_ts"))
    # Una alerta cuenta aunque alguien la marque como revisada: lo que encontró sigue ahí. Solo no cuenta si puede ser de la
    # persona, y ella la marcó: la política de su trabajo no se va a ir. Y si ya no se ve, falta que alguien la revise.
    has_alert = status.get("state") == "alert" or any(
        entry["level"] == "alerta" and not (entry["reviewed"] and can_be_yours(entry)) for entry in entries.values())
    has_warning = any(entry["level"] == "aviso" for entry in pending_entries(entries))
    # Marcar como revisado que falta un permiso no hace que se haya podido mirar.
    unseen = folder.problems or is_incomplete(folder, status) or any(
        entry["code"] == "blocked" for entry in entries.values())
    if not checked or checked.timestamp() <= int(since):
        print("waiting")
    elif has_alert:
        print("alert")
    elif unseen:
        print("incomplete")
    else:
        print("warning" if has_warning else "clean")


def clear(folder: Folder) -> None:
    with folder.store.lock():
        status, entries = load_for_person(folder)  # antes de borrar: el cambio perdido solo está en el registro
        now = local_time()
        event = new_event(now, "info", f"Registro borrado el {now:%d/%m/%Y} a las {now:%H:%M}")
        folder.store.write(LOG, to_line(event))
        update_status(folder, status, entries)


def export(folder: Folder, path: str) -> None:
    """El registro, y antes lo que sigue abierto y ya no está en él porque se borró."""
    with folder.store.lock():
        entries = load_open(folder, {})
        folder.problems.clear()  # con la lista dañada también se exporta: eso ya lo dice el estado
        text = folder.store.read(LOG) or ""
    fields = new_event(local_time(), "info", "")
    lost = [
        {name: entry[name] for name in fields} for entry in entries.values()
        if f'"id": {json.dumps(entry["id"])}' not in text
    ]
    text = "".join(map(to_line, sorted(lost, key=lambda event: parse_time(event["ts"])))) + text
    # Fuera del turno: un disco lento no debe frenar la vigilancia.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as file:
        file.write(text.encode("utf-8", "replace"))


# Cada orden, con las cantidades de argumentos que admite.
COMMANDS = {
    "reconcile": (reconcile, range(1, 11)), "add": (add, [4]), "review": (review, [1, 2, 3]), "accept": (accept, [1, 2]),
    "ack": (ack, [0]), "pending": (pending, [0]), "clear": (clear, [0]), "export": (export, [1]),
    "verdict": (verdict, [1]), "baseline-saved": (baseline_saved, [0]),
}


def main(argv: List[str]) -> int:
    problems: List[str] = []
    code = 3
    try:
        data, name, *args = argv if len(argv) > 1 else ["", ""]
        command, counts = COMMANDS.get(name, (None, []))
        if len(args) not in counts:
            raise UsageError
        folder = Folder(data)
        problems = folder.problems
        command(folder, *args)
    except UsageError:
        print(USAGE, file=sys.stderr)
        return 2
    except Refused as refusal:
        code = 3 if problems else refusal.code  # quizá la clave estaba en lo que no se pudo leer
        problems.append(str(refusal))
    except Exception as error:  # sin capturar saldría con 1, que significa «no existe»
        problems.append(str(error) or type(error).__name__)
    if not problems:
        return 0
    print("events.py: " + "; ".join(dict.fromkeys(problems)), file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
