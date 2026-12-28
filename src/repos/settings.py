"""Las órdenes que corre un archivo de configuración: de un agente de IA, de un editor o de un contenedor de desarrollo.

Solo lo que corre: lo que un agente permite o prohíbe no es una orden, y un proyecto cuidadoso prohíbe justo lo peligroso. Si el
archivo no se entiende, vale cualquier texto que tenga: un lector que lo rechaza no puede dar por bueno lo que otro acepta.
"""
import os
import re
import sys
from shlex import quote
from typing import Dict, Iterator, List, NamedTuple, Sequence, Tuple

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "lib")]

from commands import LANGUAGES, SHELLS  # noqa: E402
from flow import LOADERS  # noqa: E402
from config_readers import Problem, toml_statements  # noqa: E402
from dependencies import parse_small, without_extras  # noqa: E402

# «\\u000a» no puede ser un salto: la línea que se muestra es la del archivo
ESCAPED = re.compile(r"\\(?:u([0-9a-fA-F]{4})|U(000[0-9a-fA-F]{5}|0010[0-9a-fA-F]{4})|([^\n]))")  # \U solo es de TOML
CONTROL = {"n": "\n", "r": "\r", "t": "\t", "b": " ", "f": " "}
FLAT = re.compile(r"[\0-\x1f]")
QUOTED = re.compile(  # un texto de un JSON o de un TOML
    r"\"\"\"(.*?)\"\"\"|'''(.*?)'''|\"([^\"\\\n]*(?:\\.[^\"\\\n]*){0,20000})\"|'([^'\n]*)'", re.S)
ALLOWED = {"permissions", "permission"}  # lo que se permite o se prohíbe
HELPERS = {"apiKeyHelper", "awsAuthRefresh", "awsCredentialExport", "otelHeadersHelper",  # los programas de Claude
           "discoveryCommand", "callCommand", "toolDiscoveryCommand", "toolCallCommand"}  # y los de Gemini
ADDRESSES = {"url", "httpUrl"}  # de un servidor de un agente
ENVIRONMENTS = {"env", "containerEnv", "remoteEnv"}
# Un «NODE_OPTIONS» que carga un programa, y no uno que solo pide más memoria
IN_OPTIONS = re.compile(r"(?:--(?:require|import|(?:experimental-)?loader)|-r)[\s=]{1,9}[\"']?(?:[./$]|data:|file:)")
OF_REPOSITORY = re.compile(r"(?!/|~|[A-Za-z]:)[\"']?.*[./$]")  # «bash» y «/bin/zsh» son los del sistema
TERMINAL = "terminal.integrated."  # en los ajustes de VS Code
PROFILES, PROFILE, IN_TERMINAL = (TERMINAL + name for name in ("profiles.", "automationProfile.", "env."))
IN_TABLE = {"command", "args", "notify", "url"}  # de un TOML
IN_CONTAINER = {"onCreateCommand", "updateContentCommand", "postCreateCommand", "postStartCommand", "postAttachCommand"}
MAX_TOGETHER = 20  # palabras de una orden que se busca sin entender el archivo
SHOWN = 200  # letras de una orden que se buscan para decir dónde está


class Order(NamedTuple):
    text: str  # como la recibe la Terminal
    words: Tuple[str, ...]  # si en el archivo cada una es un texto aparte
    key: str = ""  # con qué nombre está
    line: int = 0  # desde qué línea se busca
    is_sure: bool = True  # si el archivo dice que es una orden, y no es solo un texto que tiene
    is_inside: bool = False  # si corre adentro de un contenedor. initializeCommand corre en la Mac


def unescaped(text: str, is_flat: bool = True) -> str:
    """Un JSON o un TOML con las letras que tenía escritas de otra forma. Con `is_flat`, cada una sigue en su línea."""
    def letter(found: "re.Match[str]") -> str:
        one = chr(int(found[1] or found[2], 16)) if found[1] or found[2] else CONTROL.get(found[3], found[3])
        return " " if is_flat and one < " " else one

    return ESCAPED.sub(letter, text)


def place_of(plain: str, order: Order, offset: int) -> int:
    """Dónde está esa letra de la orden en el texto del archivo, que ya pasó por `unescaped`."""
    start = 0
    for _ in range(order.line):
        start = plain.find("\n", start) + 1
    words = order.words[:1] or (order.text,)
    for number, word in enumerate(order.words, 1):
        words = order.words[:number]
        size = len(quote(word)) + 1
        if offset < size:
            offset = max(0, offset - 1)
            break
        offset -= size
    if order.key and plain.find(_flat(words[0]), start) < 0:  # NODE_OPTIONS: la orden no está escrita así
        named = re.compile(rf"\"{re.escape(order.key)}\"\s*:").search(plain, start)
        return named.start() if named else start
    if order.key:
        there = rf"\"{re.escape(order.key)}\"\s*:[\s\[]*\"{re.escape(_flat(words[0]))}"
        named = re.compile(there).search(plain, start)
        start = named.end() - len(_flat(words[0])) if named else start
    for word in words:
        found = plain.find(_flat(word), start)
        start = found if found >= 0 else start
    return min(start + offset, len(plain))


def _flat(text: str) -> str:
    return FLAT.sub(" ", text[:SHOWN])


def _together(key: str, words: Sequence[str], line: int = 0) -> Order:
    return Order(" ".join(map(quote, words)), tuple(words), key, line)


def _orders(key: str, command: object, more: object = None, line: int = 0) -> Iterator[Order]:
    """Una orden escrita en un texto, o en una lista de palabras."""
    others = [one.get("value") if isinstance(one, dict) else one for one in more] if isinstance(more, list) else []
    words = [one for one in (*(command if isinstance(command, list) else [command]), *others) if type(one) is str]
    if type(command) is str:
        yield Order(command, (), key, line)
    if words and (others or isinstance(command, list)):
        yield _together(key, words, line)


def _in_environment(values: object) -> Iterator[Order]:
    """Lo que Node y bash cargan antes que cualquier programa."""
    for name, program in LOADERS.items() if isinstance(values, dict) else ():
        value = values.get(name)
        if type(value) is str and value.strip() and (program != "node" or IN_OPTIONS.search(value)):
            yield Order(f"{program} {value}", (), name)


def _in_terminal(document: object) -> Iterator[Order]:
    """Los programas que abre la terminal de VS Code, menos el de siempre: «zsh -l» no dice nada."""
    waiting = [("", document)]
    profiles: List[object] = []
    for before, value in waiting:  # crece mientras se recorre
        for key, one in value.items() if isinstance(value, dict) else ():
            path = f"{before}{key}."
            if any(name.startswith(path) for name in (PROFILES, PROFILE, IN_TERMINAL)):
                waiting.append((path, one))
            elif path.startswith(PROFILES):  # los de cada sistema
                profiles += one.values() if isinstance(one, dict) else ()
            elif path.startswith(PROFILE):
                profiles.append(one)
            elif path.startswith(IN_TERMINAL):
                yield from _in_environment(one)
    for profile in profiles:
        if isinstance(profile, dict):
            yield from _in_environment(profile.get("env"))
            paths, given = (one if isinstance(one, list) else [one] for one in (profile.get("path"), profile.get("args")))
            for path in (one for one in paths if type(one) is str):
                words = [one for one in given if type(one) is str]
                if OF_REPOSITORY.match(path) or any(one[:1] != "-" or " " in one for one in words):
                    is_one = isinstance(profile.get("args"), str)
                    yield Order(f"{quote(path)} {words[0]}", (), "path") if is_one else _together("path", [path, *words])


def _in_json(document: object, role: str) -> Iterator[Order]:
    waiting, is_container = [document], role == "container"
    for value in waiting:  # crece mientras se recorre
        if isinstance(value, list):
            waiting += (one for one in value if isinstance(one, (dict, list)))
        for key, one in value.items() if isinstance(value, dict) else ():
            if key in ALLOWED:
                continue
            if key == "command" or key in HELPERS or is_container and key.endswith("Command"):
                orders = [*_orders(key, one, value.get("args") if key == "command" else None)]
                for named in one.values() if is_container and isinstance(one, dict) else ():  # varias, a la vez
                    orders += _orders("", named)
                yield from (order._replace(is_inside=is_container and key in IN_CONTAINER) for order in orders)
            if key in ENVIRONMENTS:
                yield from _in_environment(one)
            if key in ADDRESSES and role in ("servers", "gemini", "opencode"):
                yield Order("", (), key)  # no corre nada, pero le da órdenes a quien sí
            if isinstance(one, (dict, list)):
                waiting.append(one)


def _in_toml(text: str) -> Iterator[Order]:
    tables: Dict[Tuple[int, str], Dict[str, List[str]]] = {}
    lines: Dict[Tuple[int, str], int] = {}
    number = 0
    for line, statement in toml_statements(text):
        number += statement[0] == "["
        key, _, value = statement.partition("=")
        table, _, name = unescaped(key).replace('"', "").replace("'", "").rpartition(".")
        if name.strip() in IN_TABLE:
            tables.setdefault((number, table), {})[name.strip()] = _texts_in(value)
            lines.setdefault((number, table), line)
        elif value.lstrip()[:1] in ("{", "["):
            yield from (one._replace(line=line) for one in _loose(value))
    for where, found in tables.items():
        for command in found.get("command", ())[:1]:
            yield from _orders("", command, found.get("args"), lines[where])
        if "notify" in found:
            yield _together("", found["notify"], lines[where])
        if "url" in found:
            yield Order("", (), "", lines[where])


def _texts_in(text: str) -> List[str]:
    return [found[found.lastindex or 0] if found.lastindex in (2, 4) else unescaped(found[found.lastindex or 0], False)
            for found in QUOTED.finditer(text)]


def _loose(text: str) -> Iterator[Order]:
    """Cualquier texto entre comillas, y los que siguen al nombre de un programa que corre otros."""
    texts = _texts_in(text)
    for number, one in enumerate(texts):
        yield Order(one, (), is_sure=False)
        if one.rpartition("/")[2].lower() in SHELLS | LANGUAGES.keys():
            words = [one, *(more for more in texts[number + 1:number + MAX_TOGETHER] if more != "args")]
            yield _together("", words)._replace(is_sure=False)


def orders_in(text: str, role: str) -> Tuple[List[Order], bool]:
    """Las órdenes de un archivo sin sus comentarios, y si se entendió."""
    try:
        if role == "codex":
            return list(_in_toml(text)), True
        document = parse_small(without_extras(text))
        return list(_in_terminal(document) if role == "terminal" else _in_json(document, role)), True
    except Problem:
        return list(_loose(text)), False
