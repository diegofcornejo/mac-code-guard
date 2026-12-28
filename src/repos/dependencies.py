"""Las dependencias de un proyecto de JavaScript que no vienen del registro oficial de npm: de una dirección, de un repositorio
o de otro registro. Lo que se pide lo entiende specs.py; las listas, lockfiles.py, y la configuración de cada gestor,
config_readers.py: los mismos que usa npm-guard."""
import json
import os
import re
import sys
from codecs import BOM_UTF8
from typing import Any, Callable, Dict, Iterator, List, NamedTuple, Tuple

HERE = os.path.dirname(os.path.realpath(__file__))
SRC = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(SRC, "npm-guard"), os.path.join(SRC, "lib")]

from config_readers import Document, NotUnderstood, Number, Problem, bare, pairs_in, parse, parse_json, text_of  # noqa: E402
from lockfiles import (  # noqa: E402
    GROUPS, HOST, MAX_LOCK, MAX_PACKAGES, PNPM_LOCKS, PUBLIC_REGISTRY, READERS, UNREADABLE, Node, Package, Seen, nodes_in,
    yaml_values,
)
from signs import Sign, sign, without_comments  # noqa: E402
from specs import understand  # noqa: E402

MAX_SPEC = 2000  # letras
# Lo que ocupa un documento depende de cuántos valores tiene, y no de sus letras: 2 MB de «1,» ocupaban 150
MAX_OPTIONS = 20_000  # de un package.json, o de la configuración de un gestor
VALUES, LINES = ",{[", "\n,"  # lo que hay antes de cada valor en un JSON, y en lo que se escribe por líneas
LINE_ENDS = [end.encode() for end in "\x85\u2028\u2029"]  # para algunos lectores de YAML
IN_ASCII = bytes(one if one < 128 else ord("^") for one in range(256))  # no está en ningún nombre, ni un YAML la rechaza
ODD_SERVER = re.compile(r"//[^\s\"'/]{0,300}\^")
CODE = "foreign_dependency"
LOCKS = {*READERS, *UNREADABLE}


class LockLimits(NamedTuple):
    """Hasta dónde se lee una lista de paquetes: entra la de un proyecto normal con 20.000. La peor ocupa menos de 512 MB."""
    size: int = MAX_LOCK  # bytes
    values: int = 400_000  # de una de npm o de bun
    lines: int = 300_000  # de una de pnpm, y también sus comas
    packages: int = MAX_PACKAGES


class Sources(Seen):
    """De una lista solo hace falta de dónde viene cada paquete: guardar lo demás que dice llenaría la memoria."""

    class NoDict(Dict[str, Any]):
        def setdefault(self, key: str, default: Any = None) -> Any:
            return default

    class NoList(List[Any]):
        def append(self, one: Any) -> None:
            pass

    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.strange, self.users, self.missing = self.NoDict(), self.NoDict(), self.NoList()

    def ask(self, place: str, entry: Dict[str, object]) -> None:
        pass

    def note_hash(self, node: Node, text: object, address: object = True) -> None:
        pass


def _check_size(text: str, marks: str, limit: int = MAX_OPTIONS) -> None:
    if sum(map(text.count, marks)) > limit:
        raise Problem("tiene demasiados datos, y no se leyó")


def parse_small(text: str) -> object:
    """Un JSON que no llena la memoria. NotUnderstood si no se entiende, y Problem si es demasiado grande."""
    _check_size(text, VALUES)
    return parse_json(text)


class Repeated(List[object]):
    """Los valores de un nombre que está varias veces: cada gestor puede tomar uno distinto."""


def values_of(document: object, name: str) -> List[object]:
    found = document.get(name) if isinstance(document, dict) else None
    return found if isinstance(found, Repeated) else [found]


def _all_of(pairs: List[Tuple[str, object]]) -> Dict[str, object]:
    found: Dict[str, object] = {}
    for name, value in pairs:
        if name not in found:
            found[name] = value
            continue
        old = found[name]
        if not isinstance(old, Repeated):
            old = found[name] = Repeated([old])
        old.append(value)
    return found


# Un texto, un comentario, o una coma de más. Un comentario que no se cierra llega hasta el final
NOT_PLAIN = re.compile(r"\"[^\"\\\n]*(?:\\.[^\"\\\n]*){0,20000}\"|//[^\n]*|/\*(?:.*?\*/|.*)|,(?=\s*[}\]])", re.S)


def without_extras(text: str) -> str:
    """Un JSON sin los comentarios ni las comas de más que aceptan bun y los editores."""
    for _ in range(2):  # la coma puede quedar al final cuando ya no está el comentario
        text = NOT_PLAIN.sub(lambda found: found[0] if found[0][0] == '"' else " " * (found[0][0] == "/"), text)
    return text


def parse_loose(text: str) -> object:
    """Un JSON con comentarios, comas de más o nombres repetidos, que quedan como `Repeated`. NotUnderstood si ni así."""
    _check_size(text, VALUES)
    try:
        return json.loads(without_extras(text), parse_int=Number, parse_float=Number, object_pairs_hook=_all_of)
    except (ValueError, RecursionError) as error:
        raise NotUnderstood() from error


def _asked(value: object, name: str = "") -> Iterator[Tuple[str, str]]:
    """Cada «nombre: lo que se pide». Los de `overrides` pueden ir unos dentro de otros."""
    waiting = [(name, value)]
    for name, value in waiting:  # crece mientras se recorre
        if isinstance(value, Repeated):
            waiting += [(name, one) for one in value]
        elif isinstance(value, dict):
            waiting += [(name if key == "." else key, one) for key, one in value.items()]
        elif type(value) is str and not value.startswith("$"):  # «$x» es lo que ya se pide con el nombre x
            yield name, value


def asked_in(text: str) -> Iterator[Sign]:
    """Lo que pide un package.json. Termina con un Problem si no es un JSON sencillo: después de dar lo que sí se entendió."""
    problem = None
    try:
        document = parse_small(text)
    except NotUnderstood as error:
        if not text.strip():
            return
        problem, document = error, parse_loose(text)
    groups = [one for group in (*GROUPS, "overrides", "resolutions") for one in values_of(document, group)]
    groups += (one for pnpm in values_of(document, "pnpm") for one in values_of(pnpm, "overrides"))
    seen: Dict[Tuple[str, str], None] = {}
    for group in groups:
        seen.update(dict.fromkeys(_asked(group) if isinstance(group, dict) else ()))
    for name, spec in seen:
        # Lo que no se entiende se dice
        if len(spec) > MAX_SPEC or understand(name, spec).kind in ("git", "web", "unknown"):
            place = re.search(rf"{re.escape(json.dumps(name, ensure_ascii=False))}\s{{0,99}}:\s{{0,99}}\"", text)
            yield sign(CODE, text, place.start() if place else 0, name)
    if problem:
        raise problem


def plain_lock(name: str, content: bytes) -> bytes:
    """Una lista con «^» en vez de lo que no es ASCII, que ahí solo está en lo que escribió el autor de un paquete: con un solo
    emoji, Python guarda 4 bytes por cada letra de todo el texto."""
    start = len(BOM_UTF8) if content.startswith(BOM_UTF8) else 0
    for end in LINE_ENDS if name in PNPM_LOCKS else ():
        content = content.replace(end, b"\r")  # lockfiles.py tampoco la acepta en un YAML
    return content[:start] + content[start:].translate(IN_ASCII)


def locked_in(name: str, content: bytes, limits: LockLimits) -> Iterator[Sign]:
    """Lo que trae una lista, una vez cada lugar de donde viene. Problem si no se entiende."""
    content = content if content.isascii() else plain_lock(name, content)
    _check_size(content.decode("latin-1"), *((LINES, limits.lines) if name in PNPM_LOCKS else (VALUES, limits.values)))
    seen: Dict[Tuple[str, str], Package] = {}
    for number, node in enumerate(nodes_in(name, content, Sources(name))):
        if number == limits.packages:
            raise Problem("tiene demasiados paquetes, y no se leyó")
        if isinstance(node, Package) and node.source not in ("", "archivo"):
            seen.setdefault((node.source, node.repository), node)
    text = content.decode("utf-8-sig", "replace") if seen else ""  # recién ahora: antes estaba el documento
    for source, repository in seen:
        node = seen[(source, repository)]
        named = re.search(rf"(?<![\w.-]){re.escape(node.name)}(?=[\"'@:(])", text)
        place = named.end() if named else 0
        there = text.find(repository.partition("/")[2] or source, place)  # la dirección va después del nombre
        yield sign(CODE, text, there if there >= 0 else place, node.name)
    if ODD_SERVER.search(content.decode("latin-1")):
        raise Problem("un servidor tiene letras que no son ASCII, y no se sabe cuál es")


# --- De qué registro ---

YARN_REGISTRY = re.compile(r"https://registry\.yarnpkg\.com/*")  # el de siempre de yarn, que es el mismo de npm
OF_YARN = re.compile(  # --install.registry es la opción «--registry» de esa orden
    r"^[^\S\n]*[\"']?(?:--(?:[\w-]{1,30}\.)?)?((?:@[^\s\"':]{1,214}:)?registry)[\"']?[:=\s][^\S\n]*[\"']?([^\s\"']*)", re.M)
OF_YAML = "npmRegistryServer"
IN_MAP = re.compile(rf"{OF_YAML}[\"']?\s{{0,9}}:\s{{0,9}}([^\s,}}]*)")
Registries = Iterator[Tuple[str, str, str]]  # el scope, "" si es para todos, cómo se escribe la opción, y la dirección


def _of_npm(content: bytes) -> Registries:
    for name, entry in parse("npm", Document(content)).found.items():
        if name == "registry" or name.startswith("@") and name.endswith(":registry"):
            yield name.rpartition(":")[0], name, entry.value or ""


def _of_yarn(content: bytes) -> Registries:
    text = text_of(content)
    if "\\" in text:  # puede ser cualquier nombre
        raise NotUnderstood()
    for name, address in OF_YARN.findall(text):
        yield name.rpartition(":")[0], name, address


def _of_new_yarn(content: bytes) -> Registries:
    text = text_of(content).replace("\r\n", "\n")
    if set(text) & set("\r\0\x85\u2028\u2029"):  # para algunos lectores también terminan la línea
        raise NotUnderstood()
    for _, path, value in yaml_values(text):
        if path[-1] == OF_YAML:
            yield "@" + path[-2] if len(path) > 1 else "", OF_YAML, value
        elif value.startswith("{"):
            if "\\" in value:
                raise NotUnderstood()
            yield from (("", OF_YAML, bare(one)) for one in IN_MAP.findall(value))


def _of_bun(content: bytes) -> Registries:
    found = parse("bun", Document(content)).found
    scopes = pairs_in(found["scopes"].value or "", "bun") if "scopes" in found else {}
    if scopes is None:
        raise NotUnderstood()
    options = {"": found["registry"].value or ""} if "registry" in found else {}
    options.update(("@" + name.lstrip("@"), value) for name, value in scopes.items())
    for scope, value in options.items():
        yield scope, scope or "registry", bare((pairs_in(value, "bun") or {}).get("url", value))


CONFIGURATIONS: Dict[str, Callable[[bytes], Registries]] = {
    ".npmrc": _of_npm, ".yarnrc": _of_yarn, ".yarnrc.yml": _of_new_yarn, "bunfig.toml": _of_bun}


def registries_in(name: str, content: bytes, text: str) -> Iterator[Sign]:
    """Los registros que pone la configuración de un gestor y no son el oficial. Problem si no se entiende. De la dirección solo
    sale el servidor: el resto puede tener una contraseña."""
    _check_size(text, LINES)
    shown = without_comments(text, True)
    for scope, option, address in CONFIGURATIONS[name](content):
        if PUBLIC_REGISTRY.fullmatch(address) or YARN_REGISTRY.fullmatch(address):
            continue
        host = HOST.fullmatch(address)
        place = max(shown.find(address or option), 0)
        yield Sign(CODE, text.count("\n", 0, place) + 1, f"{option}: {host[1].lower() if host else '?'}", scope)
