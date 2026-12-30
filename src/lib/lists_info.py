"""Lo que la ventana muestra de las listas de dominios, el buscador y los scripts de instalación permitidos.

`info` reúne en un JSON lo que se sabe de las cinco listas: su nombre, qué tienen, cuántas entradas, la fecha de su
contenido, la versión de su fuente, la huella de lo que vale en esta Mac y la última aplicada, cuándo se aplicaron y de
dónde salen. Dice
también cuándo se buscaron listas nuevas, cuáles hay pendientes y qué paquetes pueden ejecutar scripts de instalación en
el .npmrc de la persona.
Sale de `etc/lists.json`, de `etc/lists/` y `repos/data/` de la raíz instalada, de DATA/lists-check.json y de allow_list,
la misma implementación que `mcg npm-guard permitir`. Nada de acá ejecuta ni hace `source` de una lista, ni toca lo
instalado: solo se lee. Lo que no se entiende se deja de lado, y nunca rompe la ventana.

`search` busca un dominio en las listas que valen en esta Mac, sin red: en cuáles está, si coincide exacto o lo cubre
una entrada o una terminación, y qué servidor RDAP le toca. La consulta se lee como la lee domains.py: en minúsculas, sin
espacios ni camino, y con «xn--» donde hay otras letras. Las excepciones de suffixes.txt y shared_hosting.txt, como
«!www.ck», dicen que ese nombre no es una terminación pública: nunca se devuelven como si cubrieran, y lo que cubre la
consulta es la terminación que queda, la misma que da domains._suffix.

Uso: lists_info.py info [--root ROOT] [--data DATA]    imprime un objeto JSON
     lists_info.py search CONSULTA [--root ROOT]      imprime un objeto JSON
Sale con 0 si salió bien y 2 si el uso es incorrecto.
"""
import hashlib
import json
import os
import stat
import sys
import unicodedata
from typing import Any, Dict, List, Optional, Sequence, Tuple

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT_DEFAULT = os.path.dirname(HERE)  # en lo instalado, la carpeta de MacCodeGuard
sys.path[:0] = [HERE, os.path.join(ROOT_DEFAULT, "npm-guard"), os.path.join(ROOT_DEFAULT, "repos")]

import allow_list  # noqa: E402
import domains  # noqa: E402
import lists_state  # noqa: E402
import lists_store  # noqa: E402
from events import parse_object, parse_time  # noqa: E402

MAX_APPLIED = 256 * 1024  # bytes de etc/lists.json, como list_update.py
MAX_MANIFEST = 64 * 1024  # bytes del manifiesto de fábrica
MAX_QUERY = 300  # letras de la consulta que se miran
MAX_TEXT = 4000  # letras de cada texto, como guarda la app
MAX_REASON = 200  # letras del motivo que ve la persona
DATA_DEFAULT = os.path.join(os.path.expanduser("~"), "Library", "Application Support", "MacCodeGuard")
USAGE = "Uso: lists_info.py info [--root ROOT] [--data DATA] | lists_info.py search CONSULTA [--root ROOT]\n"

# Cómo se llama y se explica cada lista en la ventana. Las tres últimas salen de una fuente pública.
LABELS = {
    "known.txt": "Dominios de malware",
    "pass_through.txt": "Servicios de paso",
    "suffixes.txt": "Terminaciones públicas",
    "shared_hosting.txt": "Alojamientos compartidos",
    "rdap.txt": "Servidores RDAP",
}
DESCRIPTIONS = {
    "known.txt": "Los dominios de quien publicó malware en npm. Un proyecto que llega a uno de ellos se marca «No lo clones».",
    "pass_through.txt": "Servicios legítimos que un ataque usa para recibir lo que roba. Casi ningún proyecto normal los "
                       "necesita.",
    "suffixes.txt": "Terminaciones bajo las que cualquiera puede registrar un dominio.",
    "shared_hosting.txt": "Alojamientos que dan un nombre a cualquiera.",
    "rdap.txt": "A quién se le pregunta la fecha de un dominio, según su terminación.",
}
SOURCES = {
    "known.txt": "Reportes de OSV",
    "pass_through.txt": "Escrita a mano",
    "suffixes.txt": "Public Suffix List",
    "shared_hosting.txt": "Public Suffix List",
    "rdap.txt": "IANA",
}
CURATED_NAMES = ("known.txt", "pass_through.txt")
RULE_NAMES = ("suffixes.txt", "shared_hosting.txt")


def _clean(text: Any, limit: int = MAX_TEXT) -> str:
    """Un texto en una línea y sin caracteres que engañen a la Terminal."""
    if not isinstance(text, str):
        return ""
    safe = "".join(letter if letter.isprintable() else " " for letter in text[:limit])
    return " ".join(safe.split())[:limit]


def _folders(root: Optional[str]) -> Tuple[str, str, str]:
    """La raíz instalada, la carpeta de las listas de fábrica y la de las actualizadas."""
    base = ROOT_DEFAULT if root is None else root
    return base, os.path.join(base, "repos", "data"), os.path.join(base, "etc", "lists")


def _read_regular(path: str, limit: int) -> Optional[bytes]:
    """Los bytes de un archivo normal, sin seguir enlaces ni leer más de `limit`. None si no está o no sirve."""
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            return None
        pieces, left = [], limit + 1
        while left > 0:
            piece = os.read(descriptor, min(left, 1 << 16))
            if not piece:
                break
            pieces.append(piece)
            left -= len(piece)
    except OSError:
        return None
    finally:
        os.close(descriptor)
    data = b"".join(pieces)
    return data if len(data) <= limit else None


def _day(value: Any) -> Optional[str]:
    """El día de una fecha como «2026-12-29» o de una con hora, como las de etc/lists.json. None si no sirve."""
    if lists_store.is_date(value):
        return value
    if isinstance(value, str) and parse_time(value) and lists_store.is_date(value[:10]):
        return value[:10]
    return None


# --- etc/lists.json y el manifiesto de fábrica ---


def _applied(base: str) -> Dict[str, Any]:
    """Lo que dice etc/lists.json de la raíz: cuándo se aplicó la última lista y qué se sabe de cada una.

    Lo que no se entiende se deja de lado. Una entrada a la que le faltan datos sirve igual para lo que trae.
    """
    found: Dict[str, Any] = {"updated": None, "lists": {}}
    raw = _read_regular(os.path.join(base, "etc", "lists.json"), MAX_APPLIED)
    if raw is None:
        return found
    try:
        document = parse_object(raw.decode("utf-8"))
    except UnicodeDecodeError:
        return found
    if not isinstance(document, dict) or isinstance(document.get("version"), bool) or document.get("version") != 1:
        return found
    if parse_time(document.get("updated")):
        found["updated"] = document["updated"]
    lists = document.get("lists")
    if not isinstance(lists, dict):
        return found
    for name, entry in lists.items():
        if name not in lists_store.LISTS or not isinstance(entry, dict):
            continue
        known: Dict[str, Any] = {}
        if isinstance(entry.get("sha256"), str) and lists_store.SHA256.fullmatch(entry["sha256"]):
            known["sha256"] = entry["sha256"]
        if isinstance(entry.get("date"), str) and _day(entry["date"]):
            known["date"] = entry["date"]
        count = entry.get("count")
        if not isinstance(count, bool) and isinstance(count, int) and count >= 1:
            known["count"] = count
        if isinstance(entry.get("version"), str) and lists_store.VERSION.fullmatch(entry["version"]):
            known["version"] = entry["version"]
        if known:
            found["lists"][name] = known
    return found


def _manifest(data_dir: str) -> Dict[str, Dict[str, Any]]:
    """Lo que dice el manifiesto de fábrica (repos/data/lists.json) de cada lista que sirve."""
    raw = _read_regular(os.path.join(data_dir, "lists.json"), MAX_MANIFEST)
    if raw is None:
        return {}
    try:
        document = parse_object(raw.decode("utf-8"))
    except UnicodeDecodeError:
        return {}
    if not isinstance(document, dict) or isinstance(document.get("version"), bool) or document.get("version") != 1:
        return {}
    lists = document.get("lists")
    if not isinstance(lists, dict):
        return {}
    return {name: entry for name, entry in lists.items()
            if name in lists_store.LISTS and not lists_store.entry_errors(name, entry)}


def _effective(name: str, data_dir: str, overlay: str) -> Tuple[Optional[bytes], Optional[str]]:
    """Los bytes y la huella de la lista que vale en esta Mac, o None si no se puede leer."""
    try:
        raw = lists_store.read(name, data_dir, overlay)
    except (lists_store.Invalid, OSError):
        return None, None
    return raw, hashlib.sha256(raw).hexdigest()


def _allowed(npmrc: Optional[str]) -> Tuple[List[str], Optional[str]]:
    """Los paquetes que pueden ejecutar scripts de instalación, y por qué no se pudo saberlo."""
    try:
        return allow_list.read(npmrc), None
    except (ValueError, OSError) as error:
        reason = _clean(str(error), MAX_REASON) or type(error).__name__
        return [], f"No se pudo leer la lista de scripts de instalación permitidos ({reason})."


# --- Lo que ve la ventana ---


def info(root: Optional[str] = None, data: Optional[str] = None, npmrc: Optional[str] = None) -> Dict[str, Any]:
    """Lo que se sabe de las listas y de los scripts permitidos, con la forma que lee la ventana."""
    base, data_dir, overlay = _folders(root)
    applied = _applied(base)
    manifest = _manifest(data_dir)
    state = lists_state.load(DATA_DEFAULT if data is None else data)
    entries: List[Dict[str, Any]] = []
    available: List[str] = []
    for name in lists_store.LISTS:
        raw, sha = _effective(name, data_dir, overlay)
        was = applied["lists"].get(name, {})
        pending = state["available"].get(name)
        if pending is not None and pending.get("sha256") not in (sha, was.get("sha256")):
            available.append(name)
        count = version = None
        if raw is not None:
            try:
                good = lists_store.validate(name, raw)
                count, version = good["count"], good["version"]
            except lists_store.Invalid:
                pass
        # La fecha del contenido sale del manifiesto que describe esa misma lista: el de fábrica si es la que se
        # instaló, la de la última búsqueda si el contenido es el que ofrece main, y si no, el día en que se aplicó.
        when = None
        for source in (manifest.get(name), pending, was):
            if source is None or sha is None or source.get("sha256") != sha:
                continue
            when = _day(source.get("date"))
            if when:
                break
        entries.append({
            "name": name,
            "label": LABELS[name],
            "description": DESCRIPTIONS[name],
            "count": count,
            "date": when,
            "version": version,
            "updated": was.get("date") if parse_time(was.get("date")) else None,
            "source": SOURCES[name],
            "sha256": sha,
            "appliedSha256": was.get("sha256"),
        })
    allowed, allowed_error = _allowed(npmrc)
    return {
        "updated": applied["updated"],
        "checked": state["checked"],
        "available": available,
        "lists": entries,
        "allowed": allowed,
        "allowedError": allowed_error,
    }


# --- Buscar un dominio ---


def _normal(text: str) -> Optional[str]:
    """La consulta como se escribe en el DNS, o None si no puede ser un dominio.

    Se lee como domains.py: sin esquema, camino, puerto, usuario ni comillas, en minúsculas, y con «xn--» donde hay otras
    letras, dichas como las escriba macOS.
    """
    value = unicodedata.normalize("NFKC", text[:MAX_QUERY]).strip().lower().replace("。", ".")
    if "://" in value:
        value = value.split("://", 1)[1]
    value = value.partition("#")[0].partition("?")[0].partition("/")[0].rpartition("@")[2].partition(":")[0]
    value = value.strip(".")
    if value.startswith("*."):
        value = value[2:]
    if not value or value.startswith("!"):
        return None
    labels: List[str] = []
    for label in value.split("."):
        if not label:
            return None
        if not label.isascii():
            if len(label) >= domains.MAX_LABEL - 4 or not label.isprintable():
                return None
            label = domains._punycode(label)  # la misma que usa domains.py, para que «ñ» dé el mismo «xn--»
        if not domains.LABEL.fullmatch(label):
            return None
        labels.append(label)
    name = ".".join(labels)
    return name if len(name) <= 253 else None


def _tails(name: str) -> List[str]:
    """`name` y cada sufijo suyo que empieza después de un punto, del más largo al más corto."""
    labels = name.split(".")
    return [".".join(labels[start:]) for start in range(len(labels))]


def _covers(entries: List[str], name: str) -> Optional[str]:
    """La entrada que cubre la consulta: la misma, o el sufijo suyo que está en la lista, como en domains.kind_of."""
    return next((one for one in _tails(name) if one in entries), None)


def _rule(rules: List[str], name: str) -> Optional[str]:
    """La terminación o el alojamiento que cubre la consulta, buscada como en domains._suffix.

    Una excepción como «!www.ck» dice que ese nombre no es una terminación pública, así que no se devuelve como si lo
    cubriera: lo que cubre la consulta es la terminación que queda debajo, «ck», igual que devuelve domains._suffix.
    """
    labels = name.split(".")
    for size in range(min(len(labels), domains.MAX_SUFFIX), 0, -1):
        end = ".".join(labels[-size:])
        if f"!{end}" in rules:  # la excepción de un comodín: ese nombre no es una terminación pública
            return ".".join(labels[-(size - 1):]) if size > 1 else None
        if end in rules:
            return end
        rest = end.partition(".")[2]
        if rest and f"*.{rest}" in rules:
            return f"*.{rest}"
    return None


def _entries(data_dir: str, overlay: str) -> Dict[str, List[str]]:
    """Las entradas de las listas que valen en esta Mac. Una que no se puede leer se deja de lado."""
    found: Dict[str, List[str]] = {}
    for name in lists_store.LISTS:
        try:
            raw = lists_store.read(name, data_dir, overlay)
        except (lists_store.Invalid, OSError):
            continue
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            continue
        lines = [line for line in text.split("\n") if line and not line.startswith("#")]
        if lines:
            found[name] = lines
    return found


def search(query: str, root: Optional[str] = None) -> Dict[str, Any]:
    """Dónde está ese dominio en las listas de esta Mac, sin red."""
    _, data_dir, overlay = _folders(root)
    name = _normal(query)
    found: List[Dict[str, Any]] = []
    answer: Dict[str, Any] = {"query": name or _clean(query, 80), "matches": found}
    if not name:
        return answer
    lists = _entries(data_dir, overlay)
    servers: Dict[str, str] = {}
    for line in lists.get("rdap.txt", []):
        ending, _, server = line.partition(" ")
        if ending and server:
            servers.setdefault(ending, line)
    server = servers.get(name.rpartition(".")[2])
    rdap = server.partition(" ")[2].strip() if server else None
    for list_name in CURATED_NAMES:
        cover = _covers(lists.get(list_name, []), name)
        if cover:
            found.append({"list": list_name, "entry": cover, "rdap": rdap,
                          "kind": "exact" if cover == name else "covered"})
    for list_name in RULE_NAMES:
        rule = _rule(lists.get(list_name, []), name)
        if rule:
            found.append({"list": list_name, "entry": rule, "rdap": rdap,
                          "kind": "exact" if rule == name else "covered"})
    if server is not None:
        found.append({"list": "rdap.txt", "entry": server, "kind": "server", "rdap": rdap})
    return answer


# --- La orden ---


def _options(arguments: Sequence[str], names: Sequence[str]) -> Optional[Tuple[List[str], Dict[str, str]]]:
    """Las opciones con su valor, y lo que queda suelto. None si hay algo que no se entiende."""
    values: Dict[str, str] = {}
    rest: List[str] = []
    index = 0
    while index < len(arguments):
        argument = arguments[index]
        if argument in names:
            if index + 1 >= len(arguments) or not arguments[index + 1]:
                return None
            values[argument] = arguments[index + 1]
            index += 2
            continue
        if argument.startswith("-"):
            return None
        rest.append(argument)
        index += 1
    return rest, values


def main(arguments: Sequence[str]) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    if not arguments:
        sys.stderr.write(USAGE)
        return 2
    command, rest = arguments[0], list(arguments[1:])
    if command == "info":
        parsed = _options(rest, ("--root", "--data"))
        if parsed is None or parsed[0]:
            sys.stderr.write(USAGE)
            return 2
        result = info(parsed[1].get("--root"), parsed[1].get("--data"))
    elif command == "search":
        parsed = _options(rest, ("--root",))
        if parsed is None or len(parsed[0]) != 1:
            sys.stderr.write(USAGE)
            return 2
        result = search(parsed[0][0], parsed[1].get("--root"))
    else:
        sys.stderr.write(USAGE)
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
