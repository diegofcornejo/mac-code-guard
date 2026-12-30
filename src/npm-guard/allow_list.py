"""La lista de paquetes que pueden ejecutar scripts de instalación, en el .npmrc de la persona.

La usan npm-guard (mcg npm-guard permitir y quitar) y la ventana, para que las dos lean y escriban igual. Se escribe
`allow-scripts=a,b@1.2.3`, como lo entiende npm y como lo lee config_readers: lo que no es de esta opción queda como
estaba, con sus comentarios, su BOM y sus finales de línea. Un nombre o una versión que no tiene forma válida no se
escribe: lanza ValueError.
"""
import os
import re
import stat
import sys
from typing import List, Optional, Sequence

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "lib")]  # con -I, Python no busca en la carpeta del programa

from config_readers import ALLOW_SCRIPTS, JS_SPACE, Document, Problem, parse, read_file  # noqa: E402

TITLE = re.compile(rf"\[[^\]]*\][{JS_SPACE}]*")
OPTIONS = (ALLOW_SCRIPTS, ALLOW_SCRIPTS + "[]")
# Como npm: nombre en minúsculas o mayúsculas, con alcance opcional, y una versión o un rango sin espacios.
NAME = re.compile(r"(?:@[A-Za-z0-9][A-Za-z0-9._~-]*/)?[A-Za-z0-9][A-Za-z0-9._~-]*\Z")
VERSION = re.compile(r"[0-9A-Za-z^~<>=][0-9A-Za-z.^~<>=|+-]{0,63}\Z")
MAX_NAME = 214


def path(home: Optional[str] = None) -> str:
    """Dónde está el .npmrc de la persona: NPM_CONFIG_USERCONFIG, npm_config_userconfig o ~/.npmrc."""
    given = os.environ.get("NPM_CONFIG_USERCONFIG") or os.environ.get("npm_config_userconfig")
    if given:
        return os.path.realpath(given)
    return os.path.join(os.path.expanduser(home if home is not None else "~"), ".npmrc")


_default_path = path


def package_name(entry: str) -> str:
    """Sin su versión: @scope/pkg@1.2.3 es @scope/pkg."""
    return entry[:1] + entry[1:].split("@")[0]


def _quoted(text: object) -> str:
    value = text if isinstance(text, str) else repr(text)
    safe = "".join(letter if letter.isprintable() else "?" for letter in value[:60])
    return f"«{safe}{'…' if len(value) > 60 else ''}»"


def _check(entry: object) -> str:
    """El nombre como se guarda, o ValueError si no es un nombre o un nombre@versión válido."""
    bad = ValueError(f"{_quoted(entry)} no es un nombre de paquete que se pueda permitir. "
                     "Escríbelo como «sharp» o «sharp@1.2.3».")
    if not isinstance(entry, str) or not entry or not entry.isascii():
        raise bad
    cut = entry.find("@", 1) if entry.startswith("@") else entry.find("@")
    name, version = (entry, "") if cut < 0 else (entry[:cut], entry[cut + 1:])
    if (not name or len(name) > MAX_NAME or not NAME.fullmatch(name)
            or (cut >= 0 and not VERSION.fullmatch(version))):
        raise bad
    return entry


def _entries(document: Document, layout: object) -> List[str]:
    """Los permitidos, como los lee npm. Lanza ValueError si no se entiende el archivo."""
    if layout.scripts is None:
        raise ValueError("no se entiende qué paquetes están permitidos en este archivo")
    entries = [entry.strip() for place in layout.scripts for entry in document.value(place).split(",")]
    return [entry for entry in entries if entry]


def _read_content(content: bytes) -> List[str]:
    document = Document(content)
    try:
        layout = parse("npm", document)
    except Problem as error:
        raise ValueError(str(error) or "no se entiende este archivo") from error
    return _entries(document, layout)


def read(path: Optional[str] = None) -> List[str]:
    """Los paquetes permitidos, tal como están escritos. Lanza ValueError si el archivo no se puede leer o no se entiende."""
    target = _default_path() if path is None else path
    try:
        content = read_file(target).content
    except Problem as error:
        raise ValueError(str(error)) from error
    return _read_content(content or b"")


def _name_of(body: str) -> str:
    """El nombre de la opción de esa línea de .npmrc, o "" si no es una."""
    if TITLE.fullmatch(body):
        return ""
    key = body.partition("=")[0]
    return re.split("[;#]", key)[0].strip(JS_SPACE + "\"'")


def _rewrite(content: bytes, entries: Sequence[str]) -> bytes:
    """El archivo con una sola línea de allow-scripts con esas entradas, o sin ella si no hay ninguna.

    Quita las líneas viejas de allow-scripts y allow-scripts[] (también las que quedaron después de una sección, que npm
    ya no lee) y pone la nueva donde estaba la primera, o antes de la primera sección. Lo demás queda igual.
    """
    document = Document(content)
    bodies = document.bodies()
    boundary = len(bodies)
    removed = []
    for index, body in enumerate(bodies):
        if boundary == len(bodies) and TITLE.fullmatch(body):
            boundary = index
        if _name_of(body) in OPTIONS:
            removed.append(index)
    target = min(removed[0], boundary) if removed else boundary
    before = sum(1 for index in removed if index < target)
    insert_at = target - before
    if removed:
        document.delete(removed, reopen_last_line=False)
    if entries:
        document.insert(insert_at, [f"{ALLOW_SCRIPTS}={','.join(entries)}"])
    return document.content()


def _save(file: object, data: bytes) -> None:
    """Escribe el archivo de la persona sin romper enlaces y conservando sus permisos."""
    target = file.path
    folder = os.path.dirname(target) or "."
    temp = os.path.join(folder, f".{os.path.basename(target)}.{os.urandom(8).hex()}.tmp")
    descriptor = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        view = memoryview(data)
        while view:
            view = view[os.write(descriptor, view):]
        mode = stat.S_IMODE(file.info.st_mode) if file.info is not None else 0o600
        os.fchmod(descriptor, mode)
    except BaseException:
        os.close(descriptor)
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise
    os.close(descriptor)
    try:
        os.replace(temp, target)
    except BaseException:
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise


def change(add: Sequence[str], remove: Sequence[str], path: Optional[str] = None) -> List[str]:
    """Agrega y quita nombres de allow-scripts sin duplicar. Devuelve la lista final.

    Lo que no es un nombre válido lanza ValueError antes de tocar el archivo. Lo que ya estaba escrito por la persona y
    no es de esta opción queda igual.
    """
    adds = [_check(entry) for entry in add]
    removes = [_check(entry) for entry in remove]
    target = _default_path() if path is None else path
    try:
        file = read_file(target)
    except Problem as error:
        raise ValueError(str(error)) from error
    content = file.content or b""
    current = _read_content(content)
    wanted = list(current)
    found = set(wanted)
    for name in adds:
        if name not in found:
            found.add(name)
            wanted.append(name)
    if removes:
        names = set(removes)
        wanted = [entry for entry in wanted if entry not in names and package_name(entry) not in names]
    if wanted == current:
        return wanted
    _save(file, _rewrite(content, wanted))
    return wanted
