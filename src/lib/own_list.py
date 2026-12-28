"""La lista propia: los dominios y archivos de inicio que la persona suma a los del repositorio.

Está junto al programa instalado, donde solo root escribe: ningún programa la cambia sin la contraseña de la Mac.
Es un texto con una entrada por línea, «domain sitio-raro.com» o «file .config/zsh/alias.zsh», y esa ruta empieza
en la carpeta personal. Que no exista es una lista vacía. Una que no se entiende es un error, nunca una lista vacía.

Las órdenes que cambian algo corren como root, desde own-list.zsh. Por eso las rutas llegan como argumentos y no del
entorno, nada sigue enlaces, y los archivos de la persona no se tocan: de su ruta solo se mira cómo está escrita. Lo
que hay ahí lo mira `check`, que corre como la persona.

Los dominios y archivos del repositorio llegan en variables de entorno, desde indicators.zsh.

Uso: own_list.py LISTA HOSTS add|remove domain|file VALOR         cambia la lista y, con un dominio, el bloque de HOSTS
     own_list.py LISTA HOSTS apply                                escribe el bloque otra vez, con las dos partes; si la
                                                                  lista está dañada, con lo que ya bloqueaba
     own_list.py LISTA HOSTS clear                                quita el bloque y la lista
     own_list.py LISTA HOSTS check add|remove domain|file VALOR HOME   no cambia nada: imprime VALOR como se guarda
     own_list.py LISTA HOSTS domains                              imprime los dominios propios, o por qué no se puede
Para root, un archivo se escribe como «~/x» o como está en la lista. Con HOME también vale la ruta completa.
Sale con 1 si lo rechazó, 2 si el uso es incorrecto y 3 si no se pudo guardar. El motivo sale en una línea.
"""
import contextlib
import errno
import fcntl
import os
import re
import signal
import stat
import sys
import time
import unicodedata
from typing import Callable, Iterator, List, NamedTuple, Optional, Sequence, Tuple

SYSTEM_HOSTS = "/etc/hosts"
FISH_FOLDER = ".config/fish/conf.d"  # el repositorio vigila todos los *.fish que haya aquí
PLACE = "tu lista de dominios y archivos"

MAX_ENTRIES = 50  # de cada tipo
MAX_BYTES = 64 * 1024  # las más largas que se aceptan caben justo
MAX_HOSTS = 16 * 1024 * 1024  # hay listas de bloqueo de varios megas
MAX_FILE = 512 * 1024  # de un archivo de inicio: rcfiles.py no revisa uno más grande
MAX_DOMAIN = 253
MAX_NAME = 255  # letras de 16 bits: es el límite de macOS, así que un nombre real puede pasar de 255 bytes
MAX_PATH = 1023  # bytes de una ruta de macOS
LOCK_SECONDS = 10

START = "# mac-code-guard inicio"
END = "# mac-code-guard fin"
# Como las escribe este programa, también si alguien guardó el archivo con saltos de línea de Windows.
BLOCKED_LINE = re.compile(r"^(0\.0\.0\.0|::) (\S+)\r?\n", re.M)

ACTIONS = ("add", "remove")
KINDS = ("domain", "file")


class ListError(Exception):
    """No se puede hacer. El texto es para la persona."""


class DamagedList(ListError):
    """La lista existe, pero no se puede leer o no se entiende."""

    def __init__(self, reason: str, path: str) -> None:
        super().__init__(
            f"No se puede leer {PLACE}: {reason}. Está en «{path}». Corrígela ahí o, para empezar de cero, bórrala con "
            f"«sudo -k rm \"{path}\"» y vuelve a instalar mac-code-guard.")
        self.reason = reason


class SaveError(ListError):
    """No se pudo guardar."""


class Unusable(Exception):
    """Hay algo ahí, pero no es un archivo que se pueda leer. El texto dice qué tiene."""


class UsageError(Exception):
    """La orden está mal escrita."""


class OwnList(NamedTuple):
    domains: Tuple[str, ...]
    files: Tuple[str, ...]


# --- Lo que viene del repositorio ---


def indicator(name: str) -> List[str]:
    """Las entradas de una lista de indicators.zsh. Una vacía es un error: con ella, todo parecería limpio."""
    values = os.environ[name].split()
    if not values:
        raise KeyError(name)
    return values


def is_fish_file(path: str) -> bool:
    folder, _, name = path.rpartition("/")
    return folder == FISH_FOLDER and name.endswith(".fish")


def is_from_repository(kind: str, value: str) -> bool:
    if kind == "domain":
        return value in indicator("C2_DOMAINS")
    return value in indicator("STARTUP_FILES") or is_fish_file(value)


# --- Lo que escribe la persona ---


def quote(text: str) -> str:
    """Un texto que no se aceptó: corto, en una línea y sin caracteres que engañen a la Terminal."""
    safe = "".join(letter if letter.isprintable() else "?" for letter in text[:60])
    return f"«{safe}{'…' if len(text) > 60 else ''}»"


def normalize_domain(text: str) -> str:
    """Acepta lo que se copia del navegador: «https://Sitio-Raro.com:443/x» es «sitio-raro.com»."""
    error = ListError(f"{quote(text)} no es un dominio. Escríbelo como sale en el navegador, por ejemplo «sitio-raro.com».")
    rest = text.strip().lower()
    scheme = re.match(r"[a-z][a-z0-9+.-]*://", rest)
    host = re.split(r"[/?#\\]", rest[scheme.end():] if scheme else rest, 1)[0]
    if scheme:  # sin él, lo que lleva @ es un correo, y bloquearía el sitio de quien lo da
        host = host.rpartition("@")[2]
    if len(host) > 4 * MAX_DOMAIN:  # con tildes sueltas puede ser más largo que como se guarda
        raise error
    host = re.sub(r":[0-9]*\Z", "", host)
    host = host[:-1] if host.endswith(".") else host
    if not host.isascii():
        try:
            encoded = host.encode("idna").decode()
            # Python cambia algunas letras que el navegador conserva, y sería otro sitio: «faß» no es «fass».
            if encoded.encode().decode("idna") != unicodedata.normalize("NFC", host):
                raise error
        except UnicodeError:
            raise error from None
        host = encoded
    labels = host.split(".")
    if len(host) > MAX_DOMAIN or not all(re.fullmatch(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels):
        raise error
    if labels[-1][0].isdigit():  # así reconoce el navegador una dirección
        raise ListError(f"{quote(text)} es una dirección IP. Solo se bloquean nombres, por ejemplo «sitio-raro.com».")
    if len(labels) == 1:
        raise error
    return host


def can_exist(name: str) -> bool:
    """Si macOS acepta ese nombre de archivo."""
    try:
        os.fsencode(name)
    except UnicodeEncodeError:
        return False
    return "\0" not in name and len(name.encode("utf-16-le", "surrogatepass")) <= 2 * MAX_NAME


def normalize_file(text: str, home: str) -> str:
    """Acepta «~/x» y la ruta completa, y devuelve la que empieza en la carpeta personal. No abre nada."""
    home = home.rstrip("/")
    if text.startswith("~/"):
        path = text[2:]
    elif home and text.startswith(home + "/"):
        path = text[len(home) + 1:]
    else:
        raise ListError(
            f"{quote(text)} no es un archivo de tu carpeta personal. Escribe su ruta completa, o con ~/ al comienzo.")
    parts = [part for part in path.split("/") if part not in ("", ".")]
    path = "/".join(parts)
    if any(unicodedata.category(letter) in ("Cc", "Cf", "Cs", "Zl", "Zp") for letter in path):
        raise ListError(f"{quote(text)} tiene caracteres que no se ven. Cámbiale el nombre a ese archivo.")
    if not parts or parts[0] == "~" or ".." in parts or not all(map(can_exist, parts)) or len(path.encode()) > MAX_PATH:
        raise ListError(f"{quote(text)} no es la ruta de un archivo. No puede llevar «..» ni ser demasiado larga.")
    return path


# --- Leer ---


def read_file(path: str, limit: int) -> Tuple[bytes, os.stat_result]:
    """Falla con FileNotFoundError solo si no hay nada ahí."""
    try:
        # Sin NONBLOCK, un FIFO espera para siempre.
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY)
    except FileNotFoundError:
        raise
    except OSError as error:
        raise Unusable("es un enlace" if error.errno == errno.ELOOP else f"no se puede abrir ({error.strerror})") from error
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise Unusable("es una carpeta" if stat.S_ISDIR(info.st_mode) else "no es un archivo normal")
        with open(descriptor, "rb", closefd=False) as file:
            data = file.read(limit + 1)
    except OSError as error:
        raise Unusable(f"no se puede leer ({error.strerror})") from error
    finally:
        os.close(descriptor)
    if len(data) > limit:
        raise Unusable(f"pasa de {limit // 1024} KB")
    return data, info


def read_list(path: str) -> Optional[bytes]:
    """None si no existe."""
    try:
        return read_file(path, MAX_BYTES)[0]
    except FileNotFoundError:
        return None
    except Unusable as error:
        raise DamagedList(str(error), path) from error


def is_saved_form(kind: str, value: str) -> bool:
    """Si es una entrada como las que se guardan."""
    try:
        return (normalize_domain(value) if kind == "domain" else normalize_file(f"~/{value}", "")) == value
    except ListError:
        return False


def parse(data: bytes, path: str) -> OwnList:
    """`path` es de dónde salió, para decirlo si está dañada."""
    entries = {kind: {} for kind in KINDS}  # diccionarios: sin repetidas y en orden
    try:
        lines = data.decode("utf-8").split("\n")
    except UnicodeDecodeError:
        raise DamagedList("no es texto", path) from None
    for number, line in enumerate(lines[:-1] if not lines[-1] else lines, 1):
        kind, _, value = line.partition(" ")
        if kind not in KINDS or not is_saved_form(kind, value):
            raise DamagedList(f"la línea {number} no se entiende", path)
        entries[kind][value] = True
        if len(entries[kind]) > MAX_ENTRIES:
            raise DamagedList(f"tiene más de {MAX_ENTRIES} entradas del mismo tipo", path)
    return OwnList(*(tuple(entries[kind]) for kind in KINDS))


def load(path: str) -> OwnList:
    return parse(read_list(path) or b"", path)


# --- El bloque de /etc/hosts ---


def split_hosts(current: str) -> Tuple[str, List[str], str]:
    """Lo que va antes del bloque, los dominios que bloquea y lo que va después.

    Del bloque solo son de este programa las parejas que escribe, «0.0.0.0 X» y «:: X». Cualquier otra línea la puso la
    persona, y pasa a lo que va después. Un bloque nuevo va al comienzo: así no importa si el archivo termina sin salto
    de línea.
    """
    starts, ends = ([*re.finditer(rf"^[ \t]*{re.escape(mark)}[ \t\r]*(\n|\Z)", current, re.M)] for mark in (START, END))
    if (len(starts), len(ends)) not in ((0, 0), (1, 1)) or (starts and starts[0].start() > ends[0].start()):
        raise SaveError(
            f"No se cambió nada: las marcas del bloqueo, «{START}» y «{END}», no están completas en {SYSTEM_HOSTS}.")
    if not starts:
        return "", [], current
    block = current[starts[0].end():ends[0].start()]
    lines = [match.groups() for match in BLOCKED_LINE.finditer(block)]
    second = {domain for address, domain in lines if address == "::"}
    pairs = dict.fromkeys(
        domain for address, domain in lines
        if address == "0.0.0.0" and domain in second and is_saved_form("domain", domain))
    others = BLOCKED_LINE.sub(lambda match: "" if match[2] in pairs else match[0], block)
    return current[:starts[0].start()], [*pairs], others + current[ends[0].end():]


def hosts_text(current: str, domains: Sequence[str]) -> str:
    """Con el bloque puesto o, si no hay dominios, sin él. Lo demás queda igual, letra por letra."""
    before, _, after = split_hosts(current)
    if not domains:
        return before + after
    lines = [START, *(f"{address} {domain}" for domain in domains for address in ("0.0.0.0", "::")), END]
    return before + "\n".join(lines) + "\n" + after


def read_hosts(path: str) -> Tuple[Optional[bytes], Optional[os.stat_result]]:
    """None si no existe."""
    try:
        return read_file(path, MAX_HOSTS)
    except FileNotFoundError:
        return None, None
    except Unusable as error:
        raise SaveError(f"No se cambió nada: {SYSTEM_HOSTS} {error}.") from error


def decode(data: Optional[bytes]) -> str:
    return (data or b"").decode("utf-8", "surrogateescape")  # así los bytes que no son texto vuelven a salir iguales


def with_block(data: Optional[bytes], domains: Sequence[str]) -> bytes:
    return hosts_text(decode(data), domains).encode("utf-8", "surrogateescape")


def all_domains(own: OwnList) -> List[str]:
    return [*dict.fromkeys((*indicator("C2_DOMAINS"), *own.domains))]


# --- Escribir ---


class Change(NamedTuple):
    path: str
    data: Optional[bytes]  # None: se borra
    info: Optional[os.stat_result] = None  # conserva ese dueño y esos permisos


def save(*changes: Change) -> None:
    """Hace todos los cambios o ninguno. Quien lea un archivo ve el contenido viejo o el nuevo.

    Primero escribe todo lo nuevo y le pone otro nombre más a lo que hay. Después solo cambia nombres, también para
    volver atrás: eso no necesita espacio en el disco ni lo impide un límite de tamaño heredado.
    """
    if not changes:
        return
    is_real = any(change.path == SYSTEM_HOSTS for change in changes)  # en una prueba no: es la Mac de verdad
    if is_real:
        import subprocess  # noqa: F401, PLC0415  (lo usa forget_names. Si no se puede cargar, no se escribe nada)
    mark = os.urandom(8).hex()
    new, old = ({change.path: f"{change.path}.{mark}.{name}.tmp" for change in changes} for name in ("new", "old"))
    *first, last = changes
    done: List[str] = []
    try:
        for change in changes:
            if change.data is not None:
                write_file(new[change.path], change.data, change.info)
        for change in first:
            with contextlib.suppress(FileNotFoundError):
                os.link(change.path, old[change.path])
        for change in first:
            put(change, new[change.path])
            done.append(change.path)
        put(last, new[last.path])  # si falla, no cambió nada: no hay que deshacerlo
    except BaseException:
        for path in done:
            go_back(path, old[path])
        raise
    finally:
        for temporary in (*new.values(), *old.values()):
            with contextlib.suppress(OSError):  # casi siempre ya no está, y no debe tapar el error original
                os.unlink(temporary)
    if is_real:
        forget_names()


def write_file(path: str, data: bytes, info: Optional[os.stat_result]) -> None:
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb") as file:
        file.write(data)
        file.flush()
        if info:
            os.fchown(file.fileno(), info.st_uid, info.st_gid)
        os.fchmod(file.fileno(), stat.S_IMODE(info.st_mode) if info else 0o644)
        os.fsync(file.fileno())


def put(change: Change, new: str) -> None:
    if change.data is not None:
        os.replace(new, change.path)
    else:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(change.path)


def go_back(path: str, old: str) -> None:
    try:
        try:
            os.replace(old, path)
        except FileNotFoundError:  # antes no había nada
            os.unlink(path)
    except OSError as error:
        raise SaveError(f"El cambio quedó a medias: no se pudo dejar {path} como estaba ({error.strerror}).") from error


def forget_names() -> None:
    """La Mac recuerda a dónde llevan los nombres que ya buscó."""
    # Tarda en cargar, y npm-guard carga este archivo con cada `yarn dev` de un proyecto que trae su yarn
    import subprocess  # noqa: PLC0415
    for order in (("/usr/bin/dscacheutil", "-flushcache"), ("/usr/bin/killall", "-HUP", "mDNSResponder")):
        with contextlib.suppress(OSError, subprocess.SubprocessError):  # el bloqueo ya quedó escrito
            subprocess.run(order, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)


def hosts_changes(path: str, domains: Sequence[str], data: Optional[bytes], info: Optional[os.stat_result]) -> List[Change]:
    """Lo que hay que escribir para que el bloque tenga esos dominios. Nada, si ya los tiene."""
    new = with_block(data, domains)
    return [Change(path, new, info)] if new != (data or b"") else []


@contextlib.contextmanager
def turn(list_path: str) -> Iterator[None]:
    """Un cambio a la vez, y sus errores de disco como SaveError.

    El archivo del turno solo lo puede abrir root: si no, cualquier programa se quedaría con él.
    """
    try:
        with open(os.open(f"{list_path}.lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600), "wb") as lock:
            deadline = time.monotonic() + LOCK_SECONDS
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise SaveError("No se cambió nada: hay otro cambio en marcha. Espera un momento.") from None
                    time.sleep(0.02)
            yield
    except OSError as error:
        raise SaveError(f"No se pudo guardar ({error.strerror}). Todo quedó como estaba.") from error


# --- Órdenes ---


def edit(own: OwnList, action: str, kind: str, value: str) -> OwnList:
    """La lista con ese cambio. El valor ya viene como se guarda."""
    entries = own.domains if kind == "domain" else own.files
    shown = value if kind == "domain" else f"~/{value}"
    if value in entries:  # se mira antes que el repositorio: una versión nueva pudo traer lo que ya era propio
        if action == "add":
            raise ListError(f"{shown} ya está en tu lista.")
        entries = tuple(entry for entry in entries if entry != value)
    elif is_from_repository(kind, value):
        raise ListError(f"{shown} viene del repositorio" + (
            ": ya está en la lista." if action == "add" else ", y lo que viene de ahí no se puede quitar."))
    elif action == "remove":
        raise ListError(f"{shown} no está en tu lista.")
    elif len(entries) >= MAX_ENTRIES:
        names = "dominios" if kind == "domain" else "archivos"
        raise ListError(f"Tu lista ya tiene {MAX_ENTRIES} {names}, que es el máximo.")
    else:
        entries = (*entries, value)
    return own._replace(domains=entries) if kind == "domain" else own._replace(files=entries)


def change(list_path: str, hosts_path: str, action: str, kind: str, value: str) -> None:
    if kind == "domain":
        value = normalize_domain(value)
    else:  # sin la carpeta personal: quién la pide no se puede saber sin confiar en el entorno
        value = normalize_file(value if value[:1] in ("", "/", "~") else f"~/{value}", "")
    with turn(list_path):
        own = edit(load(list_path), action, kind, value)
        text = "".join(f"{name} {entry}\n" for name, entries in zip(KINDS, own) for entry in entries)
        hosts = hosts_changes(hosts_path, all_domains(own), *read_hosts(hosts_path)) if kind == "domain" else []
        save(Change(list_path, text.encode()), *hosts)


def apply(list_path: str, hosts_path: str) -> None:
    """Con la lista dañada bloquea lo del repositorio y conserva lo que ya bloqueaba, y al final falla."""
    problem = None
    with turn(list_path):
        hosts, info = read_hosts(hosts_path)
        try:
            own = load(list_path)
        except DamagedList as error:
            problem = error
            own = OwnList(tuple(split_hosts(decode(hosts))[1]), ())
        save(*hosts_changes(hosts_path, all_domains(own), hosts, info))
    if problem:
        raise problem


def clear(list_path: str, hosts_path: str) -> None:
    with turn(list_path):
        save(*hosts_changes(hosts_path, (), *read_hosts(hosts_path)), Change(list_path, None))


def why_unwatchable(path: str) -> str:
    """Por qué rcfiles.py no podría revisarlo. Vacío si podría, si no existe todavía o si no se puede saber."""
    try:
        info = os.stat(path)
    except OSError as error:
        return "no se puede abrir" if error.errno == errno.ELOOP else ""
    if not stat.S_ISREG(info.st_mode):
        return "es una carpeta" if stat.S_ISDIR(info.st_mode) else "no es un archivo normal"
    return f"pasa de {MAX_FILE // 1024} KB" if info.st_size > MAX_FILE else ""


def check(list_path: str, action: str, kind: str, value: str, home: str) -> str:
    """El valor como se guarda, si root aceptaría el cambio y, si es un archivo, se podría vigilar."""
    value = normalize_domain(value) if kind == "domain" else normalize_file(value, home)
    edit(load(list_path), action, kind, value)
    if kind == "domain":
        return value
    reason = why_unwatchable(os.path.join(home, value)) if action == "add" else ""
    if reason:
        raise ListError(f"No se puede vigilar ~/{value}: {reason}.")
    return f"~/{value}"


def ignore_signals() -> None:
    """Un cambio no se queda a medias. Las dos últimas llegan por límites que se heredan."""
    for name in (signal.SIGHUP, signal.SIGINT, signal.SIGQUIT, signal.SIGTERM, signal.SIGALRM, signal.SIGXCPU):
        signal.signal(name, signal.SIG_IGN)


def run(arguments: Sequence[str]) -> str:
    """Hace lo que dice la orden y devuelve lo que se imprime."""
    if len(arguments) < 3:
        raise UsageError
    list_path, hosts_path, command, *rest = arguments
    if command == "check" and len(rest) == 4 and rest[0] in ACTIONS and rest[1] in KINDS:
        return check(list_path, *rest) + "\n"
    if command == "domains" and not rest:
        try:
            return "".join(f"{domain}\n" for domain in load(list_path).domains)
        except DamagedList as error:
            raise ListError(error.reason) from error
    ignore_signals()
    if command in ACTIONS and len(rest) == 2 and rest[0] in KINDS:
        change(list_path, hosts_path, command, *rest)
    elif command == "apply" and not rest:
        apply(list_path, hosts_path)
    elif command == "clear" and not rest:
        clear(list_path, hosts_path)
    else:
        raise UsageError
    return ""


def main(order: Callable[[Sequence[str]], str] = run, doc: str = __doc__) -> int:
    """También la usa wait_days.py, con sus órdenes y su texto."""
    code = 0
    try:
        output = order(sys.argv[1:])
    except UsageError:
        print(doc[doc.index("Uso:"):], end="", file=sys.stderr)
        return 2
    except ListError as error:
        output, code = f"{error}\n", 3 if isinstance(error, SaveError) else 1
    except KeyError as error:  # sin los indicadores, el bloque quedaría sin los dominios del atacante
        output, code = f"No se cambió nada: falta el indicador {error}. Vuelve a instalar mac-code-guard.\n", 3
    except Exception as error:  # sin capturar saldría con 1, que significa que se rechazó
        output, code = f"No se pudo terminar: {quote(str(error) or type(error).__name__)}.\n", 3
    sys.stdout.buffer.write(output.encode("utf-8", "replace"))
    sys.stdout.buffer.flush()
    return code


if __name__ == "__main__":
    sys.exit(main())
