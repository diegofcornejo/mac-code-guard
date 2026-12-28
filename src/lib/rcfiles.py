"""Archivos de inicio de la terminal: sección 4.

Lo que está escrito en ellos corre cada vez que se abre una Terminal, y ahí agrega este malware su línea.
Se informa cualquier cambio desde la revisión anterior y, mientras siga ahí, lo que parezca del malware.

Cada cambio se informa una sola vez. Por eso `check` solo prepara las copias nuevas, y la vigilancia
llama a `commit` cuando events.py ya lo registró: si algo falla en medio, se vuelve a informar.

Los archivos son los de STARTUP_FILES, los de fish y, al final, los de la lista propia. Una línea que menciona un
dominio de esa lista es un aviso y no una alerta: la persona pudo escribirla antes de agregarlo.

La vigilancia puede leer lugares protegidos. Un programa sin ese permiso podría cambiar ~/.zshrc por un
enlace a uno de ellos: lo que se lee a través de un enlace solo se compara; no se copia ni se muestra.

En la carpeta de datos: rc-index.json dice cómo estaba cada archivo, y rc-<nombre> es su copia. Lo
preparado lleva .new al final.

Los indicadores llegan en variables de entorno, desde indicators.zsh, y la ruta de la lista propia, desde common.zsh.

Uso: rcfiles.py check --home H --data D [--no-save]   hallazgos; con --no-save no prepara nada
     rcfiles.py commit --data D                       lo que preparó check pasa a ser lo conocido
Sale con 2 si el uso es incorrecto y con 3 si algo no se pudo guardar o falta un indicador.
"""
import argparse
import errno
import hashlib
import itertools
import json
import os
import re
import signal
import stat
import sys
from collections import Counter
from dataclasses import dataclass
from functools import cached_property
from itertools import chain
from typing import Dict, Iterable, Iterator, List, NamedTuple, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))  # con -I, Python no busca en la carpeta del programa

from advice import ALERT_STEPS, FIND_OUT, KEEP_AND_FIND_OUT  # noqa: E402
from events import parse_object  # noqa: E402
from own_list import (  # noqa: E402
    FISH_FOLDER, MAX_ENTRIES, MAX_FILE, PLACE, DamagedList, OwnList, can_exist, indicator, is_fish_file, is_from_repository,
    is_saved_form, load,
)
from redact import HIDDEN, redact, redact_lines  # noqa: E402
from store import O_NOFOLLOW_ANY, FileTooLarge, Store, StoreError, UnsafePath, read_only  # noqa: E402

INDEX = "rc-index.json"
NEW = ".new"

MAX_BYTES = MAX_FILE  # de un archivo
MAX_TOTAL = 1024 * 1024  # de todos: es lo que limita la memoria
MAX_SECONDS = 30  # una revisión normal tarda menos de uno
MAX_FISH = 500
MAX_TARGET = 2 * 1023  # una ruta de macOS mide hasta 1023 bytes, y al mostrarla un salto de línea ocupa dos letras
MAX_INDEX = 2 * 1024 * 1024  # interpretar JSON puede gastar 30 veces su tamaño en memoria

MAX_BLANK = 30  # el malware esconde su línea después de unas 40 vacías
HIDDEN_SHOWN = 5  # las que se muestran después de esas: la primera puede ser un señuelo
MAX_LINE = 200
MAX_RAW = 2000
MAX_FINGERPRINT = 500  # líneas
MAX_LINES_TEXT = 3000  # events.py muestra 4000 letras de cada hallazgo

ALERT = f"No abras otra Terminal, porque correría otra vez. {ALERT_STEPS[0].upper()}{ALERT_STEPS[1:]}"


# --- Lectura ---


class Unreadable(Exception):
    """Existe, pero no se pudo leer. El texto dice qué tiene de raro; vacío, macOS no deja abrirlo."""


class Damaged(Exception):
    """El índice no se entiende."""


class State(NamedTuple):
    """Lo que el índice guarda de cada archivo."""

    hash: Optional[str]  # None: es un enlace que no lleva a nada
    target: Optional[str]  # a dónde lleva, como se muestra, si es un enlace


@dataclass
class File:
    state: State
    lines: List[str]
    problem: str = ""  # por qué no se leyó completo

    @cached_property
    def shown(self) -> List[str]:
        """Las líneas, como se pueden mostrar."""
        return redact_lines(self.lines)


def show(path: str) -> str:
    return "~/" + path.replace("\n", "\\n")


def is_possible(path: str) -> bool:
    """Si se vigila, o si pudo estar en la lista propia y ya no está."""
    if is_from_repository("file", path):
        return can_exist(os.path.basename(path))
    return is_saved_form("file", path)


def fish_files(home: str) -> List[str]:
    try:
        with os.scandir(os.path.join(home, FISH_FOLDER)) as entries:
            names = [entry.name for entry in itertools.islice(entries, MAX_FISH + 1)]
    except (FileNotFoundError, NotADirectoryError):
        return []
    except OSError as error:
        raise Unreadable from error
    if len(names) > MAX_FISH:
        raise Unreadable(f"tiene más de {MAX_FISH} archivos")
    return [f"{FISH_FOLDER}/{name}" for name in sorted(names) if name.endswith(".fish")]


def split_lines(text: str) -> List[str]:
    lines = text.split("\n")  # splitlines() también corta donde la Terminal no
    return lines if lines[-1] else lines[:-1]


class Reader:
    def __init__(self, home: str) -> None:
        self.home = os.path.realpath(home)
        self.left = MAX_TOTAL

    def read(self, path: str) -> Optional[File]:
        """None si no existe."""
        full = os.path.join(self.home, path)
        try:
            descriptor, target = self.open(full)
        except (FileNotFoundError, NotADirectoryError):
            # Un enlace que no lleva a nada también es algo que alguien puso ahí.
            return File(State(None, self.target(full)), []) if os.path.islink(full) else None
        except OSError as error:
            raise Unreadable from error
        limit = min(MAX_BYTES, self.left)
        try:
            with open(descriptor, "rb") as file:
                info = os.fstat(descriptor)
                if not stat.S_ISREG(info.st_mode):
                    raise Unreadable("no es un archivo normal")
                raw = file.read(limit + 1)
        except IsADirectoryError as error:
            raise Unreadable("es una carpeta") from error
        except OSError as error:
            raise Unreadable from error
        if info.st_nlink > 1 and target is None:
            target = "otro archivo (enlace duro)"
        text = raw.decode("utf-8", "backslashreplace")  # así los bytes inválidos también se pueden mostrar
        size = len(text.encode())  # como se guarda en la copia, que tiene el mismo límite
        self.left = max(0, self.left - size)
        problem = ""
        if size > limit:
            problem = "es demasiado grande para revisarlo" if limit == MAX_BYTES else \
                "los archivos de inicio pesan demasiado entre todos"
        return File(State(hashlib.sha256(raw).hexdigest(), target), split_lines(text), problem)

    def target(self, full: str) -> str:
        real = os.path.realpath(full)
        text = show(real[len(self.home) + 1:]) if real.startswith(self.home + "/") else real.replace("\n", "\\n")
        if len(text) <= MAX_TARGET:
            return text
        # Pasando por otros enlaces, macOS abre rutas más largas. Con la huella, otro final sigue siendo un cambio.
        end = f"… (huella {hashlib.sha256(os.fsencode(real)).hexdigest()[:12]})"
        return text[:MAX_TARGET - len(end)] + end

    def open(self, full: str) -> Tuple[int, Optional[str]]:
        """El descriptor y, si se llegó por un enlace, a dónde lleva."""
        flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOCTTY  # sin NONBLOCK, un FIFO espera para siempre
        try:
            # Falla si hay un enlace en cualquier parte de la ruta. Mirarlo aparte dejaría cambiarlo en medio.
            return os.open(full, flags | O_NOFOLLOW_ANY), None
        except OSError as error:
            if error.errno != errno.ELOOP:
                raise
        return os.open(full, flags), self.target(full)


# --- Copias ---


def copy_name(path: str) -> str:
    """El nombre de la copia. Los de fish y los propios los elige cualquiera, así que se usa su hash."""
    if path in indicator("STARTUP_FILES"):
        return "rc-" + path.lstrip(".").replace("/", "-")
    return ("rc-fish-" if is_fish_file(path) else "rc-own-") + hashlib.sha256(os.fsencode(path)).hexdigest()[:32]


def is_state(value: object) -> bool:
    """Si es como lo que guarda esta revisión. Va en los avisos: un texto enorme los detendría todos."""
    if not isinstance(value, list) or len(value) != 2:
        return False
    digest, target = value
    return (digest is None or (isinstance(digest, str) and re.fullmatch("[0-9a-f]{64}", digest) is not None)) and \
        (target is None or (isinstance(target, str) and len(target) <= MAX_TARGET))


def parse_index(text: str) -> Dict[str, State]:
    """Cualquier programa puede editarlo, así que solo acepta archivos que se pueden vigilar y que pueden existir.

    Con otros serviría para leer un lugar protegido, o para que esta revisión no termine nunca. Los que ya no están
    en la lista propia también vienen: quien llama los olvida, y nunca se abren.
    """
    raw = parse_object(text) if len(text) <= MAX_INDEX else None
    if raw is None or len(raw) > len(indicator("STARTUP_FILES")) + MAX_FISH + MAX_ENTRIES:
        raise Damaged("el índice de las copias está dañado")
    index = {}
    for path, value in raw.items():
        if not is_possible(path) or not is_state(value):
            raise Damaged("el índice de las copias está dañado")
        index[path] = State(*value)
    return index


class Copies:
    """Las copias guardadas. Cualquier programa puede cambiarlas, así que tienen los límites de los archivos."""

    def __init__(self, data: str) -> None:
        self.data = data
        self.left = MAX_TOTAL
        self.is_any_lost = False

    def read(self, path: str) -> Optional[List[str]]:
        """None si no hay copia o no se puede usar."""
        end = 1  # prepare agrega un salto de línea al final, que quizá el archivo no tenía
        try:
            text = read_only(self.data, copy_name(path), min(MAX_BYTES, self.left) + end)
        except FileTooLarge:
            self.is_any_lost = True
            return None
        except (StoreError, OSError):
            return None
        if text is None:
            return None
        self.left = max(0, self.left - max(0, len(text.encode()) - end))
        return split_lines(text)


def replace(store: Store, name: str, text: Optional[str]) -> None:
    if text is None:
        store.remove(name)
    else:
        store.write(name, text)


def prepare(store: Store, known: Optional[Dict[str, State]], files: Dict[str, File], index: Dict[str, State]) -> None:
    """Deja listas las copias de lo que cambió. El índice va al final: sin él, commit no hace nada."""
    store.remove(INDEX + NEW)
    if index == known:
        return
    for path in changed(known or {}, index):
        file = files.get(path)
        is_copied = file is not None and file.state.target is None
        text = "".join(line + "\n" for line in file.lines) if file and is_copied else None
        replace(store, copy_name(path) + NEW, text)
    store.write(INDEX + NEW, json.dumps(index))


def commit(store: Store) -> None:
    text = store.read(INDEX + NEW)
    if text is None:
        return
    index = parse_index(text)
    try:
        known = parse_index(store.read(INDEX, MAX_INDEX) or "{}")
    except (Damaged, FileTooLarge):
        known = {}
    # El índice va primero: el cambio ya se registró, así que no se debe volver a informar.
    store.write(INDEX, json.dumps(index))
    for path in changed(known, index):
        name = copy_name(path)
        replace(store, name, store.read(name + NEW))
        store.remove(name + NEW)
    store.remove(INDEX + NEW)


def changed(before: Dict[str, State], now: Dict[str, State]) -> List[str]:
    return [path for path in {**before, **now} if before.get(path) != now.get(path)]


# --- Texto ---


def count(number: int, one: str, many: str) -> str:
    return f"{number} {one if number == 1 else many}"


def safe_line(line: str) -> str:
    """El comienzo de la línea, sin credenciales y con los bloques de espacios resumidos."""
    # Con un espacio normal dentro de ⟨⟩, redact creería que ahí termina el valor de una credencial.
    text = re.sub(r"\s{30,}", lambda run: f"⟨{len(run[0])}\u00a0espacios⟩", line)
    return redact(text[:MAX_RAW], cut=len(text) > MAX_RAW)


def join_lines(lines: Iterable[Tuple[str, str]]) -> str:
    """Las que quepan, cada una con lo que va antes de ella, y cuántas faltan."""
    shown: List[str] = []
    room = MAX_LINES_TEXT
    left = 0
    has_hidden = False
    for start, line in lines:
        if room > 0:
            has_hidden = has_hidden or line == HIDDEN
            text = start + safe_line(line)
            shown.append(text[:MAX_LINE] + ("…" if len(text) > MAX_LINE else ""))
            room -= len(shown[-1]) + 1
        else:
            left += 1
    if left:
        shown.append(f"… y {count(left, 'línea más, que no cabe', 'líneas más, que no caben')} aquí")
    if has_hidden:
        shown.append(f"{HIDDEN} puede ser parte de una credencial. Para ver esa línea, abre el archivo.")
    return "\n".join(shown)


# --- Señales del malware ---


class Signs(NamedTuple):
    """Las posiciones de las líneas que tienen cada señal."""

    suspicious: List[int]
    background: List[int]
    hidden: List[int]
    own_domain: List[int]
    blank_end: bool


NO_SIGNS = Signs([], [], [], [], False)
BLOCK_END = re.compile(r"[})](\s*[\d&]?>+\s*(&\d|/dev/null))*\s*&!")


def suspicious_pattern() -> "re.Pattern[str]":
    domains = "|".join(map(re.escape, os.environ["C2_DOMAINS"].split()))
    return re.compile("|".join((
        r"^\s{30,}\S",
        r"\S\s{150,}\S",
        r"&!\s*$",  # así zsh deja corriendo algo que sigue al cerrar la ventana
        r"/Library/Caches/[0-9a-f]{6,}",
        os.environ["MALWARE_PROCESS"],
        f"(?i:{domains})",
    )))


def mentions(line: str, endings: Tuple[str, ...]) -> bool:
    """Si nombra un sitio que termina así. Por palabras completas: «x.com» no está en «netflix.com»."""
    return any(f".{word[0].strip('.')}".endswith(endings) for word in re.finditer(r"[\w.-]+", line.lower()))


def find_signs(lines: List[str], pattern: "re.Pattern[str]", own_domains: Iterable[str]) -> Signs:
    signs = Signs([], [], [], [], False)
    endings = tuple(f".{domain}" for domain in own_domains)
    blank = hidden_left = 0
    for number, line in enumerate(lines):
        text = line.strip()
        if not text:
            blank += 1
            continue
        if blank > MAX_BLANK:
            hidden_left = HIDDEN_SHOWN
        blank = 0
        if hidden_left:
            hidden_left -= 1
            signs.hidden.append(number)
        if text.startswith("#"):  # un comentario no corre, y es normal alinearlo con muchos espacios
            continue
        if BLOCK_END.fullmatch(text):
            signs.background.append(number)
        elif pattern.search(line):
            signs.suspicious.append(number)
        elif endings and mentions(line, endings):
            signs.own_domain.append(number)
    return signs._replace(blank_end=blank > MAX_BLANK)


# --- Hallazgos ---


def describe_link(state: State) -> str:
    """Lo que se dice en vez de mostrar el contenido. Vacío si no es un enlace."""
    if state.target is None:
        return ""
    missing = "" if state.hash else ", que no existe"
    return f"Es un enlace a {state.target}{missing}. Por seguridad no se muestra lo que dice: ábrelo tú."


class Report:
    def __init__(self) -> None:
        self.findings: List[Tuple[str, ...]] = []

    def add(self, level: str, code: str, subject: str, title: str = "", detail: str = "", action: str = "") -> None:
        self.findings.append((level, "4", code, subject, title, detail, action))

    def blocked(self, place: str, problem: str = "") -> None:
        self.add("aviso", "blocked", place, detail=problem)  # read_findings pone los textos

    def copies_lost(self) -> None:
        self.add("cambio", "rc_copies_lost", "archivos de inicio",
                 "Se perdieron las copias de los archivos de inicio de la terminal",
                 "Con ellas se sabe qué cambió entre una revisión y otra. Ya hay copias nuevas, pero si algo cambió "
                 "justo antes, no se puede saber.",
                 "Abre ~/.zshrc y mira si hay algo que no reconozcas. Si todo está bien, márcalo como revisado.")

    def print(self) -> None:
        """Imprime lo que falta por imprimir."""
        text = "".join(field.replace("\0", "?") + "\0" for finding in self.findings for field in finding)
        sys.stdout.buffer.write(text.encode("utf-8", "backslashreplace"))
        sys.stdout.buffer.flush()
        self.findings.clear()

    # Sin números de línea: si se mueve, es el mismo problema y no debe volver a avisar.
    def add_signs(self, path: str, file: File, signs: Signs) -> None:
        shown = show(path)
        link_note = describe_link(file.state)

        def quote(numbers: List[int]) -> str:
            # Si la línea está oculta entera, sin su huella otra distinta parecería la misma alerta.
            seen = [file.lines[number] if file.shown[number] == HIDDEN else safe_line(file.shown[number])
                    for number in numbers[:MAX_FINGERPRINT]]
            fingerprint = hashlib.sha256("\n".join(seen).encode("utf-8", "replace")).hexdigest()[:12]
            is_link = file.state.target is not None
            text = link_note if is_link else join_lines(("", file.shown[number]) for number in numbers)
            return f"{text}\nHuella: {fingerprint}."

        if signs.suspicious:
            self.add("alerta", "rc_suspicious_line", shown, f"{shown} tiene una línea como las que agrega un malware conocido",
                     quote(signs.suspicious), ALERT)
        if signs.hidden:
            self.add("alerta", "hidden_content", shown, f"{shown} tiene algo escondido después de muchas líneas vacías",
                     quote(signs.hidden), ALERT)
        if signs.background:
            self.add("aviso", "rc_background_block", shown,
                     f"{shown} deja algo corriendo cada vez que abres la Terminal", quote(signs.background),
                     "Algunas configuraciones de zsh, como prezto, lo hacen. Mira qué hay en ese bloque: si lo reconoces, "
                     f"márcalo como revisado. Si no, {KEEP_AND_FIND_OUT}")
        if signs.own_domain:
            self.add("aviso", "rc_own_domain", shown, f"{shown} menciona un dominio que está en tu lista",
                     quote(signs.own_domain),
                     "Si esa línea es tuya, bórrala o márcalo como revisado. Si no la reconoces, no abras otra Terminal y no "
                     f"la borres: {FIND_OUT}")
        if signs.blank_end:
            self.add("aviso", "rc_blank_lines", shown, f"{shown} termina con muchas líneas vacías",
                     f"Son más de {MAX_BLANK} seguidas. Hay malware que las usa para esconder lo que agrega después.",
                     "Ahora no hay nada después de ellas. Bórralas, o márcalo como revisado si las pusiste tú.")

    def add_change(self, path: str, before: Optional[State], old: Optional[List[str]], file: Optional[File],
                   signs: Signs) -> None:
        shown = show(path)
        notes = []
        if file and file.state.target is not None:
            title = f"{'Cambió' if before else 'Se creó'} {shown}, que es un enlace"
            notes.append(describe_link(file.state))
            if before and before.target != file.state.target:
                notes.append("Antes era un archivo." if before.target is None else f"Antes llevaba a {before.target}.")
        else:
            if before and old is None:
                notes.append("Falta la copia anterior para comparar, porque era un enlace o se perdió.")
            first = {*signs.suspicious, *signs.hidden, *signs.background, *signs.own_domain}
            title, changes = describe(shown, before, old or [], file, first)
            notes.insert(0, changes)
        if file and file.state.hash:  # así dos cambios distintos nunca se leen igual, aunque no quepan
            notes.append(f"Huella del archivo: {file.state.hash[:12]}.")
        self.add("cambio", "rc_changed", shown, title, "\n".join(filter(None, notes)),
                 "Si fuiste tú, o un programa que acabas de instalar, márcalo como revisado. Si no, no abras otra "
                 f"Terminal y {KEEP_AND_FIND_OUT}")


def subtract(lines: List[str], others: List[str]) -> Iterator[Tuple[int, str]]:
    """Las que sobran, con su posición. Contarlas basta, y tarda lo mismo con cualquier archivo; un diff no."""
    left = Counter(others)
    for number, line in enumerate(lines):
        if left[line]:
            left[line] -= 1
        else:
            yield number, line


def describe(shown: str, before: Optional[State], old: List[str], file: Optional[File], first: set) -> Tuple[str, str]:
    """El título de un cambio y sus líneas, con las de `first` antes que las demás."""
    now = file.lines if file else []
    added, removed = list(subtract(now, old)), list(subtract(old, now))
    if before is None or file is None:
        title = f"{'Se borró' if before else 'Se creó'} {shown}"
        if now or old:
            title += f" ({count(len(now or old), 'línea', 'líneas')})"
    else:
        title = f"Cambió {shown}: {count(len(added), 'línea nueva', 'líneas nuevas')} y " \
                f"{count(len(removed), 'quitada', 'quitadas')}"
        if not added and not removed:
            title = f"Cambió {shown}"
            if now == old:
                return title, "Cambió algo que no se puede mostrar, como un salto de línea al final."
            return title, "Solo cambió el orden de las líneas."

    added.sort(key=lambda item: item[0] not in first)  # conserva el orden dentro de cada grupo
    old_shown = redact_lines(old)
    # Sin listas intermedias: un archivo puede tener cientos de miles de líneas.
    text = join_lines(chain(
        ((f"+ {number + 1}: ", file.shown[number]) for number, line in added if file and line.strip()),
        (("- ", old_shown[number]) for number, line in removed if line.strip())))
    blank = sum(not line.strip() for _, line in chain(added, removed))
    if blank:
        text += f"\nAdemás, {count(blank, 'línea vacía', 'líneas vacías')}."
    return title, text


# --- Órdenes ---


def load_own(report: Report) -> Optional[OwnList]:
    """La lista propia, o None si no se puede leer."""
    try:
        return load(os.environ["OWN_LIST"])
    except DamagedList as error:
        report.blocked(PLACE, error.reason)
        return None


def find_paths(home: str, known: Iterable[str], own_files: Iterable[str], report: Report) -> Iterator[str]:
    """Los archivos que se revisan, en orden. La carpeta de fish se abre cuando ya se revisaron los primeros.

    Los propios van al final: uno que no termina de leerse, o que gasta el límite que es de todos, no puede dejar a
    .zshrc sin revisar.
    """
    yield from indicator("STARTUP_FILES")
    try:
        fish = fish_files(home)
    except Unreadable as error:
        report.blocked(show(FISH_FOLDER), str(error))
        fish = [path for path in known if is_fish_file(path)]  # sin la lista, al menos los que ya conocía
    yield from fish
    yield from (path for path in own_files if path not in fish and path not in indicator("STARTUP_FILES"))


def read_one(reader: Reader, path: str, known: Dict[str, State], report: Report) -> Tuple[Optional[File], Optional[State]]:
    """El archivo y cómo queda en el índice. Lo que no se pudo leer completo sigue como estaba."""
    try:
        file = reader.read(path)
    except Unreadable as error:
        report.blocked(show(path), str(error))
        return None, known.get(path)
    if file and file.problem:
        report.blocked(show(path), file.problem)
        return file, known.get(path)
    return file, file.state if file else None


def check(home: str, data: str, save: bool) -> None:
    pattern = suspicious_pattern()
    report = Report()
    own = load_own(report)
    own_domains, own_files = own or ((), ())
    known, can_compare = load_known(data, report)
    # Un archivo que la persona quitó de su lista se olvida sin avisar. Sin la lista no se sabe cuáles son.
    watched = {
        path: state for path, state in (known or {}).items()
        if own is None or path in own_files or is_from_repository("file", path)
    }
    reader = Reader(home)
    files: Dict[str, File] = {}
    index: Dict[str, State] = {}
    signs: Dict[str, Signs] = {}
    for path in find_paths(reader.home, watched, own_files, report):
        file, state = read_one(reader, path, watched, report)
        if state:
            index[path] = state
        if file:
            files[path] = file
            signs[path] = find_signs(file.lines, pattern, own_domains)
            report.add_signs(path, file, signs[path])
        report.print()  # de una vez: si algo de lo que sigue falla o no termina, estas alertas no se pierden
    if own is None:  # cuando se pueda leer, sus archivos no deben parecer nuevos
        index.update((path, state) for path, state in watched.items() if not is_from_repository("file", path))
    copies = Copies(data)
    changes = changed(watched, index) if known is not None else []
    # Los propios, al final: las copias también tienen un límite entre todas.
    for path in sorted(changes, key=lambda path: not is_from_repository("file", path)):
        before = watched.get(path)
        old = copies.read(path) if before and before.target is None else None
        report.add_change(path, before, old, files.get(path), signs.get(path, NO_SIGNS))
    if copies.is_any_lost:
        report.copies_lost()
    report.print()
    if save and can_compare:
        prepare(Store(data), known, files, index)


def load_known(data: str, report: Report) -> Tuple[Optional[Dict[str, State]], bool]:
    """Lo conocido, o None si no hay con qué comparar, y si se puede guardar algo nuevo en su lugar."""
    try:
        text = read_only(data, INDEX, MAX_INDEX)
        if text is not None:
            return parse_index(text), True
        is_lost = read_only(data, "baseline.txt") is not None  # al guardarla ya había copias
    except (Damaged, FileTooLarge):
        is_lost = True
    except (StoreError, OSError) as error:
        # Sin motivo, es porque macOS no deja leerlas.
        reason = "hay algo que no es un archivo normal" if isinstance(error, UnsafePath) else ""
        report.blocked("las copias de los archivos de inicio", reason)
        return None, False
    if is_lost:
        report.copies_lost()
    return None, True


def main() -> int:
    parser = argparse.ArgumentParser(usage=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "commit"):
        command = commands.add_parser(name, usage=__doc__)
        command.add_argument("--data", required=True)
        if name == "check":
            command.add_argument("--home", required=True)
            command.add_argument("--no-save", action="store_true")
    options = parser.parse_args()
    try:
        if options.command == "check":
            signal.alarm(MAX_SECONDS)  # lo corta el sistema: Python no puede hacerlo dentro de un patrón lento
            check(options.home, options.data, not options.no_save)
        else:
            commit(Store(options.data))
    except KeyError as error:  # sin los indicadores, una Mac infectada parecería limpia
        print(f"rcfiles.py: falta el indicador {error}", file=sys.stderr)
        return 3
    except (Damaged, StoreError, OSError) as error:
        print(f"rcfiles.py: {error}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
