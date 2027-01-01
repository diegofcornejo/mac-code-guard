"""Pone y quita las protecciones en los archivos de configuración de la persona, y escribe config.json.

Uso: user_config.py apply --home HOME --part npm|pnpm|bun|yarn|zshrc [--npm-version X.Y.Z] [--days N]
     user_config.py wait --home HOME --days N --was M
     user_config.py remove --home HOME --part npm|pnpm|bun|yarn|zshrc
     user_config.py config --home HOME [--clone RUTA]

Esos archivos son de la persona, que también los cambia a mano. Lo que no es nuestro queda byte por byte, y un
archivo que no se entiende no se toca: se dice qué líneas ponerle a mano. Antes de cada cambio queda una copia en
respaldos/, dentro de la carpeta de datos.

`wait` cambia solo la espera, en todos los gestores, cuando la persona elige otros días: `--was` son los de antes. Uno mayor
que no es el de antes, ni el que está anotado como nuestro, lo puso ella, y queda. Dice una línea por cada archivo que
cambió o que no se pudo cambiar.

Lo que se cambió, y qué había antes, queda en protections.json. Con marcas en el propio archivo no bastaría: npm
escribe ~/.npmrc otra vez, sin comentarios, con cada «npm login» o «npm config set».

La lista base de scripts permitidos está vacía: no se agrega allow-scripts si no hay nada que permitir. Al aplicar se
quitan de allow-scripts los nombres de LEGACY_BASE_LIST que el registro dice que agregó mac-code-guard; los de la persona
quedan.

Nunca imprime valores, tampoco en un error: ahí hay contraseñas. Solo nombres de opciones y de archivos.

Sale con 0 si todo quedó como debe, 1 si algo le toca a la persona (dice qué), 2 si el uso es incorrecto y 3 si no se
pudo guardar en la carpeta de datos o algo falló.
"""
import contextlib
import getopt
import json
import os
import re
import stat
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parent.parent
# Con -I, Python no busca en la carpeta del programa. lib/ está en src/ en el repositorio, y arriba si está instalado.
sys.path[:0] = [str(ROOT / "src" / "lib"), str(ROOT / "lib")]

import config_readers  # noqa: E402
from config_readers import (  # noqa: E402
    ALLOW_SCRIPTS, MAX_FILE, NPM_BEFORE, NPM_SAFE, PNPM_STRICT, YARN_APPROVED, Document, File, Layout, Problem,
    approves_everyone, parse, settings,
)
from events import parse_object  # noqa: E402
from store import FileTooLarge, Store, StoreError, read_only  # noqa: E402
from wait_days import CHOICES, DEFAULT, days_text  # noqa: E402

DATA = "Library/Application Support/MacCodeGuard"
FILES = {**config_readers.FILES, "zshrc": ".zshrc"}

CONFIG = "config.json"
RECORD = "protections.json"
MAX_RECORD = 64 * 1024  # también para config.json
BACKUPS = "respaldos"

ZSHRC_LINE = (
    '[[ -r "/Library/Application Support/MacCodeGuard/shell.zsh" ]] && '
    'source "/Library/Application Support/MacCodeGuard/shell.zsh"  # mac-code-guard'
)
LOADED = "MacCodeGuard/shell.zsh"
# Una línea que lo carga: la misma regla que la sección 10 de checks.zsh. `source` o `.` donde va una orden, y después
# esa ruta. PLAIN es lo que no es comentario ni comillas; QUOTED, lo que hay que saltar entero.
PLAIN, QUOTED = r"""[^#"'\\]*""", r"""(\\.|"[^"]*"|'[^']*')"""
WORD = PLAIN.replace("#", "#;&| \t")
LOADS_GUARD = re.compile(
    rf"""({PLAIN}({QUOTED}{PLAIN})*[;&|{{(])?[ \t]*((then|else|do|if|builtin|command)[ \t]+)*(source|\\?\.)[ \t]+"""
    rf"""("[^"]*{re.escape(LOADED)}"|'[^']*{re.escape(LOADED)}'|{WORD}({QUOTED}{WORD})*{re.escape(LOADED)})([ \t;&|)}}]|$)""")
MAX_LINE = 4096  # LOADS_GUARD ocupa cientos de veces el tamaño de una línea con muchas comillas
LOADS_OLD_GUARD = re.compile(r"[^#]*npm-guard\.zsh")

BASE_LIST = ()  # los paquetes con scripts de instalación que se permiten de fábrica: ninguno, los elige la persona
# Los que agregaba mac-code-guard a allow-scripts hasta la 1.4.0. Al aplicar se quitan de la lista, solo los del registro.
LEGACY_BASE_LIST = ("esbuild", "sharp", "prisma", "@prisma/client", "@prisma/engines", "bcrypt", "@swc/core", "fsevents")
FORMATS = {"npm": "{}={}", "pnpm": "{}: {}", "bun": "{} = {}", "yarn": "{}: {}"}
NONE_IN_NPM_12 = ("allow-git", "allow-remote")  # desde npm 12, si no están valen «none», que es más estricto


class ChangedMeanwhile(Problem):
    def __init__(self) -> None:
        super().__init__("otro programa lo cambió mientras se leía")


class NotSaved(Exception):
    """La carpeta de datos no se pudo leer o escribir."""


class UsageError(Exception):
    """La orden está mal escrita."""


class Order(NamedTuple):
    """Lo que se pide."""

    command: str  # apply, wait o remove
    days: int = DEFAULT  # lo que tienen que esperar
    was: int = DEFAULT  # con `wait`, lo que esperaban antes
    skipped: Sequence[str] = ()  # las opciones que, con esa versión de npm, es más estricto no tener


# --- El archivo de la persona ---


def read_file(path: str) -> File:
    if any(os.path.islink(place) and not os.path.exists(place) for place in (path, os.path.dirname(path))):
        raise Problem("es un enlace a algo que no existe")
    return config_readers.read_file(path)


def require_replaceable(file: File) -> None:
    """El archivo nuevo toma el lugar del viejo: así cambiaría de dueño, y un enlace duro dejaría de serlo."""
    if file.info and file.info.st_uid != os.getuid():
        raise Problem("es de otro usuario")
    if file.info and file.info.st_nlink > 1:
        raise Problem("tiene más de un nombre (enlaces duros)")
    if any(os.path.exists(place) and not os.access(place, os.W_OK) for place in (file.path, os.path.dirname(file.path))):
        raise Problem("no se puede escribir")


def replace_file(path: str, file: File, content: Optional[bytes], mode: int) -> None:
    """Quien lo lea ve el contenido viejo o el nuevo. Con None, lo borra. `mode` es para uno que no existía."""
    folder, name = os.path.split(file.path)
    os.makedirs(folder, exist_ok=True)  # la de pnpm puede faltar
    temporary = os.path.join(folder, f".{name}.{os.urandom(8).hex()}.tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as new:
            if file.info:
                mode = stat.S_IMODE(file.info.st_mode)
                with contextlib.suppress(PermissionError):  # solo root puede dar cualquier grupo
                    os.fchown(fd, -1, file.info.st_gid)
            os.fchmod(fd, mode)
            new.write(content or b"")
        now = read_file(path)
        if (now.path, now.content) != (file.path, file.content):
            raise ChangedMeanwhile
        if content is None:
            os.unlink(file.path)
        elif file.info:
            os.replace(temporary, file.path)
        else:
            _put_new(temporary, file.path)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temporary)


def _put_new(temporary: str, path: str) -> None:
    try:
        os.link(temporary, path)  # a diferencia de os.replace, falla si alguien lo acaba de crear
    except FileExistsError as error:
        raise ChangedMeanwhile from error


# --- Lo que se cambió ---


class Record(NamedTuple):
    before: Dict[str, Optional[str]] = {}  # el valor que tenía cada opción que se cambió; None si no estaba
    added: Tuple[str, ...] = ()  # los nombres que se agregaron a allow-scripts
    line: bool = False  # si también es nuestra la línea que contiene lo demás: allow-scripts, o [install] en bun
    newline: bool = False  # si la última línea no tenía final
    created: bool = False  # si el archivo no existía
    wrote: int = DEFAULT  # los días de la espera que se escribió. La 1.1.0 no lo anotaba: siempre eran 7


def load_records(data: str) -> Dict[str, Record]:
    """Cualquier programa puede escribir ahí: solo cuenta lo que nosotros habríamos podido anotar."""
    try:
        raw = parse_object(read_only(data, RECORD, MAX_RECORD) or "") or {}
    except FileTooLarge:
        return {}
    except (StoreError, OSError) as error:
        raise NotSaved from error
    return {part: _valid_record(part, raw[part]) for part in FILES if isinstance(raw.get(part), dict)}


def _valid_record(part: str, raw: Dict[str, Any]) -> Record:
    before, added, wrote = raw.get("before"), raw.get("added"), raw.get("wrote")
    before = before if isinstance(before, dict) else {}
    added = added if isinstance(added, list) else []
    # Lo que pudo haber: al bajar la espera se cambia la de antes, que puede ser la más larga que se elige.
    limits = settings(part, CHOICES[-1] + 1)
    return Record(
        {setting.name: before[setting.name] for setting in limits if setting.name in before
         and (before[setting.name] is None
              or (isinstance(before[setting.name], str) and setting.is_weaker(before[setting.name])))},
        tuple(name for name in BASE_LIST + LEGACY_BASE_LIST if name in added),
        *(raw.get(field) is True for field in ("line", "newline", "created")),
        wrote if type(wrote) is int and wrote in CHOICES else DEFAULT)  # para Python, true también es 1


def save_record(data: str, part: str, record: Optional[Record]) -> None:
    records = load_records(data)
    if records.pop(part, None) is None and record is None:
        return
    if record:
        records[part] = record
    store = Store(data)
    if records:
        store.write(RECORD, json.dumps({name: item._asdict() for name, item in records.items()}, indent=1) + "\n")
    else:
        store.remove(RECORD)


def back_up(data: str, name: str, content: bytes) -> str:
    """Guarda la copia y devuelve su lugar dentro de la carpeta de datos. Nunca reemplaza otra."""
    Store(os.path.join(data, BACKUPS))
    moment = time.strftime("%Y%m%d-%H%M%S")
    for number in range(1, 1000):
        folder = os.path.join(BACKUPS, moment + (f"-{number}" if number > 1 else ""))
        store = Store(os.path.join(data, folder))
        if store.read(name, MAX_FILE) is None:
            store.write(name, content)
            return os.path.join(folder, name)
    raise StoreError("demasiados respaldos en el mismo segundo")


# --- Poner y quitar ---


class Report:
    """Lo que se le dice a la persona."""

    def __init__(self) -> None:
        self.done: List[str] = []
        self.notes: List[str] = []
        self.pending: List[str] = []  # lo que tiene que hacer a mano


def listed(names: Sequence[Any]) -> str:
    texts = [str(name) for name in names]
    return " y ".join(filter(None, (", ".join(texts[:-1]), texts[-1])))


def were(names: Sequence[str], verb: str) -> str:
    """Lo que se hizo con ellas: «se agregó a», «se agregaron a y b»."""
    return f"se {verb}{'aron' if names[1:] else 'ó'} {listed(names)}"


def loads_guard(line: str) -> bool:
    return LOADED in line and len(line) <= MAX_LINE and bool(LOADS_GUARD.match(line))


def lines_of(bodies: Sequence[str], is_one: Callable[[str], Any]) -> str:
    """«la línea 3» o «las líneas 1 y 4»: las que cumplen. Vacío si no hay ninguna."""
    numbers = [index + 1 for index, body in enumerate(bodies) if is_one(body)]
    return ("las líneas " if len(numbers) > 1 else "la línea ") + listed(numbers) if numbers else ""


def our_lines(part: str, order: Order) -> List[str]:
    if part == "zshrc":
        return [ZSHRC_LINE]
    lines = [FORMATS[part].format(setting.name, setting.value) for setting in settings(part, order.days)
             if setting.name not in order.skipped]
    scripts = [f"{ALLOW_SCRIPTS}={','.join(BASE_LIST)}"] if BASE_LIST else []
    return {
        "npm": [*lines, *scripts], "pnpm": lines, "bun": ["[install]", *lines], "yarn": lines,
    }[part]


def recorded_lines(part: str, record: Optional[Record]) -> List[str]:
    """Las que pusimos o cambiamos, según lo anotado."""
    if part == "zshrc" or not record:
        return our_lines(part, Order("remove"))
    lines = ["[install]"] if part == "bun" and record.line else []
    lines += [FORMATS[part].format(setting.name, setting.value) for setting in settings(part, record.wrote)
              if setting.name in record.before]
    return lines + ([f"{ALLOW_SCRIPTS}={','.join(record.added)}"] if record.added else [])


def by_hand(what: str, lines: Sequence[str]) -> str:
    return f"{what}:\n" + "\n".join(f"    {line}" for line in lines)


def add_by_hand(lines: Sequence[str]) -> str:
    return by_hand("Ponle a mano esta línea" if list(lines) == [ZSHRC_LINE]
                   else "Ponle a mano lo que sigue; si ya tienes un valor más estricto, déjalo", lines)


def wait_by_hand(part: str, days: int) -> str:
    """Lo mismo en una línea, solo con la espera."""
    wait = settings(part, days)[0]
    where = ", en [install]" if part == "bun" else ""
    return f"Ponle a mano «{FORMATS[part].format(wait.name, wait.value)}»{where}; si tienes uno mayor que pusiste tú, déjalo."


def package_name(entry: str) -> str:
    """Sin su versión: @prisma/client@5.0.0 es @prisma/client."""
    entry = entry.strip()
    return entry[:1] + entry[1:].partition("@")[0]


def take_out_looser(document: Document, record: Record, names: Sequence[str], report: Report) -> Record:
    """Las que pusimos cuando no había ninguna, y que con esta versión de npm es más estricto no tener."""
    found = parse("npm", document).found
    values = {setting.name: setting.value for setting in settings("npm")}
    names = [name for name in names
             if name in found and record.before.get(name, "") is None and found[name].value == values[name]]
    if names:
        document.delete([found[name].place.line for name in names], False)
        report.done.append(f"{were(names, 'quit')}: con tu versión de npm, sin eso es más estricto")
    return record._replace(before={name: value for name, value in record.before.items() if name not in names})


def what_cancels_the_wait(part: str, layout: Layout, days: int) -> List[str]:
    if part == "npm" and NPM_BEFORE in layout.found:
        return [f"tiene «before», que le gana a min-release-age: npm no espera {days_text(days)}. Quita esa línea."]
    if part == "pnpm" and PNPM_STRICT in layout.found and layout.found[PNPM_STRICT].value != "true":
        return [f"tiene «{PNPM_STRICT}», que no está en «true»: si todas las versiones de un paquete son "
                f"nuevas, pnpm instala una sin esperar {days_text(days)}. Quita esa línea."]
    if part == "yarn" and approves_everyone(layout):
        return [f"tiene «{YARN_APPROVED}», que deja sin esperar a todos los paquetes, o no se entiende a cuáles. "
                "Quita esa línea, o pon ahí solo los nombres que quieras."]
    return []


def drop_old_defaults(document: Document, layout: Layout, record: Record, report: Report) -> Record:
    """Quita de allow-scripts los nombres que agregaba mac-code-guard hasta la 1.4.0, de los que siguen en el registro."""
    legacy = [name for name in record.added if name in LEGACY_BASE_LIST]
    if not legacy:
        return record
    gone: List[int] = []
    removed: List[str] = []
    for place in layout.scripts or ():
        entries = document.value(place).split(",")
        left = [entry for entry in entries if entry.strip() not in legacy]
        if len(left) == len(entries):
            continue
        removed += [entry.strip() for entry in entries if entry.strip() in legacy and entry.strip() not in removed]
        if "".join(left).strip() or not (layout.has_script_list or record.line):
            document.replace(place, ",".join(left).strip())  # vacía, la línea queda como la había puesto la persona
        else:
            gone.append(place.line)  # era nuestra, y sin nada adentro sobra
    document.delete(gone, record.newline)
    if removed:
        report.done.append(f"{were(removed, 'quit')}: ya no se permiten paquetes de scripts de instalación de fábrica")
    return record._replace(added=tuple(name for name in record.added if name not in legacy), line=False)


def apply_settings(part: str, document: Document, record: Record, order: Order, report: Report) -> Record:
    """Pone lo que falta. Con `wait`, solo la espera."""
    is_wait = order.command == "wait"
    record = take_out_looser(document, record, order.skipped, report) if order.skipped else record
    layout = parse(part, document)
    before, names, line, wrote = dict(record.before), record.added, record.line, record.wrote
    written = {setting.name: setting.value for setting in settings(part, record.wrote)}
    wanted = settings(part, order.days)
    # Las que se cambian aunque sean mayores. La nuestra pudo quedar atrás: un cambio que no llegó a este archivo.
    old_waits = {order.was, *([record.wrote] if wanted[0].name in before else [])} - {order.days} if is_wait else set()
    old_values = {int(settings(part, days)[0].value) for days in old_waits}
    new: List[str] = []
    added: List[str] = []
    changed: List[str] = []
    todo = wanted[:1] if is_wait else wanted
    odd = [setting.name for setting in todo if setting.name in layout.found
           and not any(test(layout.found[setting.name].value or "") for test in (setting.is_enough, setting.is_weaker))]
    if part == "yarn" and odd and not is_wait:  # las dos van juntas: con una sola, yarn no quedaría protegido
        what = add_by_hand(our_lines(part, order))
        report.pending.append(f"no se entiende el valor de {listed(odd)}, así que no se cambió nada. {what}")
        todo = ()
    for setting in todo:
        entry = layout.found.get(setting.name)
        ours = FORMATS[part].format(setting.name, setting.value)
        is_old = entry is not None and entry.value is not None and setting.number(entry.value) in old_values
        if entry is None:
            if setting.name in order.skipped:
                continue
            new.append(ours)
            added.append(setting.name)
            before[setting.name] = None
        elif entry.value is not None and setting.is_enough(entry.value) and not is_old:
            continue
        elif entry.place and (is_old or setting.is_weaker(entry.value or "")):
            if setting.name not in before or entry.value != written[setting.name]:  # si no, es lo que pusimos antes
                before[setting.name] = entry.value
            document.replace(entry.place, setting.value)
            changed.append(setting.name)
        else:
            what = wait_by_hand(part, order.days) if is_wait else add_by_hand([ours])
            report.pending.append(f"no se entiende el valor de {setting.name}, así que quedó como estaba. {what}")
            continue
        if setting is wanted[0]:
            wrote = order.days

    if part == "npm" and not is_wait:
        if layout.scripts is None:
            legacy = [name for name in names if name in LEGACY_BASE_LIST]
            if legacy:  # no se sabe qué hay en esa línea, así que se dice qué quitar a mano
                report.pending.append(
                    f"no se entiende el valor de {ALLOW_SCRIPTS}, así que quedó como estaba. "
                    f"Quítale a mano lo que agregó mac-code-guard: {listed(legacy)}.")
        else:
            record = drop_old_defaults(document, layout, record, report)
            names, line = record.added, record.line
            layout = parse(part, document)  # las líneas pudieron moverse
            present = {package_name(name) for place in layout.scripts for name in document.value(place).split(",")}
            # Un nombre que ya agregamos y no está lo quitó la persona, aunque se haya ido la línea entera
            missing = [name for name in BASE_LIST if name not in present and name not in names]
            if missing:
                names = tuple(name for name in BASE_LIST if name in names or name in missing)
                text = ",".join(missing)
                if layout.has_script_list:
                    new.append(f"{ALLOW_SCRIPTS}[]={text}")
                elif layout.scripts:
                    value = document.value(layout.scripts[0])
                    end = len(value.rstrip())
                    if value[:end].endswith(","):  # con otra al final, al quitar los nuestros queda la suya
                        value = value[:end] + text + "," + value[end:]
                    else:
                        value += ("," if end else "") + text
                    document.replace(layout.scripts[0], value)
                else:
                    new.append(f"{ALLOW_SCRIPTS}={text}")
                    line = True
                (changed if layout.scripts else added).append(ALLOW_SCRIPTS)
        for name, value in NPM_SAFE.items():
            if name in layout.found and layout.found[name].value != value:
                report.pending.append(
                    f"tiene «{name}», que deja correr los scripts de instalación de cualquier paquete. Quita esa línea.")
    report.pending += what_cancels_the_wait(part, layout, order.days)
    if part == "bun" and new and layout.header is None:
        new.insert(0, "[install]")
        line = True
    document.insert(layout.insert_at, new)
    if added:
        report.done.append(were(added, "agreg"))
    if changed:
        report.done.append(were(changed, "cambi"))
    return record._replace(before=before, added=names, line=line, wrote=wrote)


def apply_zshrc(document: Document, record: Record, report: Report) -> Record:
    bodies = document.bodies()
    old = lines_of(bodies, LOADS_OLD_GUARD.match)
    if old:
        report.notes.append(
            f"también carga otro npm-guard (npm-guard.zsh, en {old}). Ese no se tocó. Cuando compruebes que el nuevo "
            "funciona, quítalo para que no haya dos.")
    if not lines_of(bodies, loads_guard):
        # Después de una barra invertida, nuestra línea sería parte de esa orden.
        last = bodies[-1] if bodies else ""
        continues = (len(last) - len(last.rstrip("\\"))) % 2
        document.insert(len(bodies), ["", ZSHRC_LINE] if continues else [ZSHRC_LINE])
        report.done.append("se agregó la línea que carga mac-code-guard")
    return record


def remove_settings(part: str, document: Document, record: Record, report: Report) -> None:
    layout = parse(part, document)
    gone: List[int] = []
    undone: List[str] = []
    ours = [(setting, layout.found[setting.name]) for setting in settings(part, record.wrote)
            if setting.name in record.before and setting.name in layout.found]
    kept = [setting.name for setting, entry in ours if entry.value != setting.value or not entry.place]
    if part == "yarn" and len(kept) == 1 and len(ours) == 2:  # las dos van juntas: si una se queda, la otra también
        other = next(setting.name for setting, _ in ours if setting.name not in kept)
        report.notes.append(f"cambiaste {kept[0]} después de instalar, así que eso quedó como lo dejaste, y {other} también, "
                            "porque van juntas. Si ya no las quieres, quítalas a mano.")
        return
    for setting, entry in ours:
        if setting.name in kept:
            continue
        previous = record.before[setting.name]
        if previous is None:
            gone.append(entry.place.line)
        else:
            document.replace(entry.place, previous)
        undone.append(setting.name)

    if part == "npm" and record.added:
        for place in layout.scripts or ():
            entries = document.value(place).split(",")
            left = [entry for entry in entries if entry.strip() not in record.added]
            if len(left) == len(entries):
                continue
            if not "".join(left).strip() and (layout.has_script_list or record.line):
                gone.append(place.line)
            else:
                document.replace(place, ",".join(left))
            if ALLOW_SCRIPTS not in undone:
                undone.append(ALLOW_SCRIPTS)
        if layout.scripts is None:
            kept.append(ALLOW_SCRIPTS)
    if part == "bun" and record.line and layout.header is not None and layout.header_options == len(gone):
        gone.append(layout.header)
    document.delete(gone, record.newline)
    if undone:
        report.done.append(f"se deshizo el cambio de {listed(undone)}")
    if kept:
        report.notes.append(f"cambiaste {listed(kept)} después de instalar, así que eso quedó como lo dejaste.")


def say_what_stays(part: str, path: str, report: Report) -> None:
    """Sin nada anotado no se sabe de quién son las protecciones que hay: no se tocan, y se dice."""
    with contextlib.suppress(Problem):  # lo que no se entiende tampoco se iba a cambiar
        found = parse(part, Document(read_file(path).content or b"")).found
        names = [setting.name for setting in settings(part, DEFAULT) if setting.name in found]
        if names:
            many = "n" if names[1:] else ""
            them = "las" if many else "la"
            report.done.append(f"{listed(names)} se queda{many}, porque no consta que mac-code-guard {them} haya puesto. "
                               f"Si ya no {them} quieres, quíta{them} a mano")


def remove_zshrc(document: Document, record: Record, report: Report) -> None:
    gone = [index for index, body in enumerate(document.bodies()) if body.strip() == ZSHRC_LINE]
    document.delete(gone, record.newline)
    if gone:
        report.done.append("se quitó la línea que carga mac-code-guard")
    left = lines_of(document.bodies(), loads_guard)
    if left:
        report.pending.append(f"todavía carga mac-code-guard en {left}, que no puso la instalación. Quítalo a mano.")


class Plan(NamedTuple):
    file: File
    content: Optional[bytes]  # None si no tiene que existir
    record: Optional[Record]
    old_record: Optional[Record]


def make_plan(order: Order, part: str, path: str, data: str, report: Report) -> Optional[Plan]:
    """Qué hay que escribir. No cambia nada. None si no hay nada que mirar."""
    old = load_records(data).get(part)
    if order.command == "remove" and old is None and part != "zshrc":
        say_what_stays(part, path, report)
        return None
    file = read_file(path)
    if order.command == "remove" and file.content is None:
        return Plan(file, None, None, old)
    record = old if old and file.content is not None else Record()  # sin el archivo, se empieza de nuevo
    document = Document(file.content or b"")
    if order.command != "remove":
        record = (apply_zshrc(document, record, report) if part == "zshrc"
                  else apply_settings(part, document, record, order, report))
        content = document.content()
        if content == (file.content or b"") and record == (Record() if old is None else old):
            return Plan(file, file.content, old, old)  # tampoco cambió lo anotado
        if content != file.content:
            require_replaceable(file)
        return Plan(file, content, record._replace(
            newline=record.newline or document.closed_last_line, created=record.created or file.content is None), old)
    if part == "zshrc":
        remove_zshrc(document, record, report)
    else:
        remove_settings(part, document, record, report)
    # Un archivo que creamos nosotros y quedó vacío sobra. Si ahora es un enlace, la persona lo movió.
    is_leftover = record.created and not document.content().strip() and not os.path.islink(path)
    content = None if is_leftover else document.content()
    if content != file.content:
        require_replaceable(file)
    return Plan(file, content, None, old)


def carry_out(command: str, part: str, path: str, data: str, plan: Plan, report: Report) -> None:
    file = plan.file
    replaces = plan.content != file.content
    if replaces and file.content is not None:
        where = back_up(data, os.path.basename(FILES[part]), file.content)
        report.notes.append(f"antes se guardó una copia en ~/{DATA}/{where}")
    if command != "remove" and plan.record != plan.old_record:
        save_record(data, part, plan.record)  # antes que el archivo: un cambio sin anotar no se podría deshacer
    if replaces:
        try:
            # «npm login» y «yarn npm login» guardan ahí la contraseña
            replace_file(path, file, plan.content, 0o600 if part in ("npm", "yarn") else 0o644)
        except BaseException as error:
            if command != "remove" and plan.record != plan.old_record:
                save_record(data, part, plan.old_record)
            if isinstance(error, OSError):
                raise Problem("no se puede escribir") from error
            raise
    if command == "remove":
        try:
            save_record(data, part, None)
        except (NotSaved, StoreError, OSError) as error:
            raise NotSaved("quedó como antes de instalar, pero no se pudo borrar lo anotado") from error


def change(order: Order, part: str, home: str) -> int:
    command = order.command
    path, data, shown = os.path.join(home, FILES[part]), os.path.join(home, DATA), f"~/{FILES[part]}"
    report = Report()
    try:
        plan = make_plan(order, part, path, data, report)
        if plan and (plan.content, plan.record) != (plan.file.content, plan.old_record):
            with Store(data).lock():
                report = Report()  # se mira otra vez: mientras se esperaba el turno pudo cambiar
                plan = make_plan(order, part, path, data, report)
                if plan:
                    carry_out(command, part, path, data, plan, report)
    except Problem as problem:
        if command == "wait":  # se lee en una ventana: ahí no hay nada que volver a correr
            print(f"{shown}: {problem}. mac-code-guard no lo cambió. {wait_by_hand(part, order.days)}")
            return 1
        again = " Vuelve a correr esto." if isinstance(problem, ChangedMeanwhile) else ""
        print(f"{shown}: {problem}.{again} mac-code-guard no lo cambió.")
        if again:
            pass
        elif command == "apply":
            print(add_by_hand(our_lines(part, order)))
        else:
            with contextlib.suppress(NotSaved):
                lines = recorded_lines(part, load_records(data).get(part))
                print(by_hand(f"Quítale a mano lo que puso mac-code-guard. Cómo estaba antes: ~/{DATA}/{BACKUPS}", lines))
        return 1
    except (NotSaved, StoreError, OSError) as error:
        reason = str(error) if isinstance(error, NotSaved) else ""
        print(f"{shown}: {reason or 'no se cambió, porque antes no se pudo guardar un respaldo'} en ~/{DATA}.")
        return 3
    if command == "wait":
        done = [f"{part} ahora espera {days_text(order.days)}."] if report.done else []
        for text in report.pending or done:  # con algo pendiente, decir que ya espera sería falso
            print(f"{shown}: {text}")
        return 1 if report.pending else 0
    nothing = "ya tenía todo" if command == "apply" else "no había nada que quitar"
    if report.done or not report.pending:
        print(f"{shown}: {'; '.join(report.done) or nothing}.")
    for text in (*report.notes, *report.pending):
        print(f"{shown}: {text}")
    return 1 if report.pending else 0


# --- config.json ---


def configure(home: str, options: Dict[str, str]) -> int:
    if not options:
        return 0
    data = os.path.join(home, DATA)
    try:
        store = Store(data)
        with store.lock():
            config = parse_object(store.read(CONFIG, MAX_RECORD) or "") or {}
            config.update(options)
            store.write(CONFIG, json.dumps(config, ensure_ascii=False) + "\n")
    except (StoreError, OSError):
        print(f"No se pudo guardar la configuración en ~/{DATA}.")
        return 3
    return 0


# --- Órdenes ---


def chosen(text: str) -> int:
    """Uno de los números que se pueden elegir, escrito igual."""
    if text not in map(str, CHOICES):
        raise UsageError
    return int(text)


def run(argv: List[str]) -> int:
    if not argv:
        raise UsageError
    command = argv[0]
    allowed = {
        "apply": ["home=", "part=", "npm-version=", "days="], "wait": ["home=", "days=", "was="],
        "remove": ["home=", "part="], "config": ["home=", "clone="],
    }.get(command)
    if not allowed:
        raise UsageError
    pairs, rest = getopt.getopt(argv[1:], "", allowed)
    options = {name[2:]: value for name, value in pairs}
    home, part, version = options.get("home", ""), options.get("part"), options.get("npm-version", "")
    if rest or not os.path.isabs(home) or not os.path.isdir(home):
        raise UsageError
    if command == "config":
        if not os.path.isabs(options.get("clone", "/")):
            raise UsageError
        return configure(home, {"clone": options["clone"]} if "clone" in options else {})
    if command == "wait":
        order = Order(command, chosen(options.get("days", "")), chosen(options.get("was", "")))
        return max([change(order, part, home) for part in config_readers.FILES])
    if part not in FILES or (version and not re.match(r"[0-9]{1,4}\.[0-9]", version)):
        raise UsageError
    is_npm_12 = part == "npm" and version and int(version.partition(".")[0]) >= 12
    return change(
        Order(command, chosen(options.get("days", str(DEFAULT))), skipped=NONE_IN_NPM_12 if is_npm_12 else ()), part, home)


def main(argv: List[str]) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        return run(argv)
    except (UsageError, getopt.GetoptError):
        print(__doc__[__doc__.index("Uso:"):__doc__.index("\n\n", __doc__.index("Uso:"))], file=sys.stderr)
        return 2
    except Exception as error:  # el texto del error podría traer un valor
        print(f"user_config.py: {type(error).__name__}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
