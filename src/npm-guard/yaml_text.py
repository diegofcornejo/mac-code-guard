"""Lee un YAML como los que escriben pnpm y yarn, o como los deja Prettier. Lo que no tiene esa forma se rechaza con Problem:
otro lector podría entender otra cosa."""
import contextlib
import os
import re
import sys
from typing import Iterator, List, Optional, Set, Tuple

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "lib")]

from config_readers import TOO_DEEP, Limit, NotUnderstood  # noqa: E402

MAX_LINE = 65536
MAX_INSIDE = 20  # tablas y listas, una adentro de otra en la misma línea


class Level:
    """Un mapa que se está leyendo: con cuánta sangría, cómo se llega a él y las claves que ya salieron."""

    def __init__(self, indent: int, path: Tuple[str, ...]) -> None:
        self.indent, self.path = indent, path
        self.keys: Set[str] = set()
        self.last = ""
        self.is_open = False  # la última clave no tiene valor en su línea: lo que tenga más sangría es suyo
        self.is_long = False  # la última se escribió «? clave», y falta su «: valor»
        self.inside: Optional[Tuple[int, bool]] = None  # lo primero que salió ahí: su sangría, y si es una lista


ESCAPED = r"\\(?:[0abtnvfre \"/\\N_LP]|x[0-9a-fA-F]{2}|u(?![dD][89a-fA-F])[0-9a-fA-F]{4}|U00(?:0[0-9a-fA-F]|10)[0-9a-fA-F]{4})"
QUOTED = re.compile(rf"'[^']*(?:''[^']*)*'|\"[^\"\\]*(?:{ESCAPED}[^\"\\]*)*\"")
COMMENT = re.compile(r" *(?: #.*)?")
FLOW_WORD = r"(?:[^ \n,\[\]{}:#]|:(?![ \n,\[\]{}]|\Z)|(?<![ \n])#)+"
FLOW = re.compile(
    rf"[ \n]*(?:(?P<mark>[,\[\]{{}}:])|(?P<text>{QUOTED.pattern}|(?!['\"#]){FLOW_WORD}(?:[ \n]+{FLOW_WORD})*))[ \n]*")
CLOSING = {"{": "}", "[": "]"}
BLOCK = re.compile(r"[|>](?:[1-9][+-]?|[+-][1-9]?)?")
ODD_START = tuple("&*!%@`,[]{}|>#?:") + ("- ",)
# Signos que YAML no acepta, o que para algunos lectores terminan la línea. También la marca BOM: aquí ya se quitó una, y pnpm
# quita dos, así que la que queda cambiaría el nombre de una clave solo para npm-guard
NOT_IN_YAML = re.compile(r"[\0-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029\ufeff\ufffe\uffff]")


def _scalar(text: str) -> str:
    """El valor que hay en lo que queda de la línea, sin comillas. Queda con ellas el que tiene algo escapado, y también el que
    parecería una lista o una tabla vacía. Si ocupa varias líneas, cada salto es un espacio."""
    if text.startswith("#"):
        return ""
    if text.startswith(("'", '"')):
        found = QUOTED.match(text)
        if not found or not COMMENT.fullmatch(text, found.end()):
            raise NotUnderstood()
        inside = found[0][1:-1].replace("\n", " ")
        if inside.startswith(("[]", "{}")) or text[0] == '"' and "\\" in inside:
            return f'"{inside}"'
        return inside.replace("''", "'") if text[0] == "'" else inside
    text, _, note = text.partition(" #")
    text = text.rstrip(" ").replace("\n", " ")
    if text.startswith(ODD_START) or text == "-" or ": " in text or text.endswith(":") or " #" in text or "\n" in note:
        raise NotUnderstood()
    return text


def _in_line(text: str) -> Iterator[Tuple[Tuple[str, ...], str]]:
    """Lo que hay en lo que queda de la línea, o en las que junta `_below`. De una tabla o una lista, lo mismo que si cada cosa
    estuviera en su propia línea: las claves que llevan a cada valor, y qué dice. En una tabla cada nombre tiene su valor, como
    en las que escribe pnpm, y solo sobra una coma si la } va en su propia línea, como la deja Prettier."""
    if not text.startswith(("{", "[")):
        yield (), _scalar(text)
        return
    # Las que siguen abiertas: con qué cierra cada una, las claves que llevan a ella y los nombres que ya salieron
    waiting: List[Tuple[str, Tuple[str, ...], Set[str]]] = []
    path: Tuple[str, ...] = ()
    after, position = ":", 0  # lo último que salió: un signo, "name" o "value"
    while waiting or not position:
        token = FLOW.match(text, position)
        if not token:
            raise NotUnderstood()
        if len(waiting) > MAX_INSIDE:
            raise Limit(TOO_DEEP)
        start, position, mark, before, found = position, token.end(), token["mark"], after, None
        close, above, names = waiting[-1] if waiting else ("", (), set())
        if mark in (":", ","):
            is_right, after = before == ("name" if mark == ":" else "value"), mark
        elif mark in ("}", "]"):
            is_right, after = mark == close and (before in ("{", "[", "value") or before == "," and (
                mark == "]" or text[start - 1] == "\n")), "value"
            found = above, before + mark if before in ("{", "[") else ""
            waiting.pop()
        elif close == "}" and before in ("{", ","):
            name = "" if mark else _scalar(token["text"])
            # Con un salto en la clave, o antes de sus dos puntos, para js-yaml 4 no tiene valor, y para los demás sí
            is_right, after = name not in names and name[:1] not in ('"', "") and name != "<<" and "\n" not in token[0], "name"
            names.add(name)
            path = (*above, name)
        else:
            is_right, after = before in (":", ",", "["), mark or "value"
            path = (*above, "-") if close == "]" else path
            if mark:
                waiting.append((CLOSING[mark], path, set()))
            else:
                found = path, _scalar(token["text"])
        if not is_right:
            raise NotUnderstood()
        if found:
            yield found
    if not COMMENT.fullmatch(text, len(text[:position].rstrip(" "))):
        raise NotUnderstood()


def _split_key(line: str) -> Optional[Tuple[str, str]]:
    """La clave y lo que sigue. None si la línea no tiene una."""
    if line[0] in "'\"":
        found = QUOTED.match(line)
        end = found.end() if found else 0
        if not found or line[end:end + 1] != ":" or line[end + 1:end + 2] not in ("", " "):
            return None
        return _scalar(found[0]), line[end + 1:].strip(" ")
    key, colon, rest = line.partition(": ")
    if not colon:
        if not line.endswith(":"):
            return None
        key = line[:-1]
    if key == "<<" or " #" in key or key.startswith(ODD_START):
        raise NotUnderstood()
    return key.rstrip(" "), rest.strip(" ")


def _is_text(line: str) -> bool:
    """Si esa línea es un texto, y no una clave ni algo de una lista."""
    with contextlib.suppress(NotUnderstood):
        return not line.startswith(ODD_START) and not _split_key(line)
    return False


def _below(lines: List[str], first: int, indent: int) -> Tuple[str, int]:
    """El valor de una clave que no lo tiene en su línea, si es lo que hay desde la línea `first`: Prettier deja ahí la tabla,
    la lista o el texto que no cabe. Va junto, con un salto donde termina cada línea, y con el número de la que sigue."""
    body = lines[first] if first < len(lines) else ""
    line = body.lstrip(" ")
    margin = len(body) - len(line)
    if not line or margin <= indent or len(line) > MAX_LINE or line[0] not in "{[" and not _is_text(line):
        return "", first
    found: List[str] = []
    size = 0
    while line and len(body) - len(line) >= margin:
        found.append(line)
        size += len(line) + 1
        if size > MAX_LINE:
            raise Limit("tiene una línea demasiado larga")
        first += 1
        body = lines[first] if first < len(lines) else ""
        line = body.lstrip(" ")
    return "\n".join(found), first


def yaml_values(text: str) -> Iterator[Tuple[int, Tuple[str, ...], str]]:
    """Cada valor de un YAML como los que escribe pnpm, o como los deja Prettier: en qué documento está, las claves que llevan a
    él, y qué dice."""
    odd = NOT_IN_YAML.search(text)
    if odd:  # no se ve en un editor: sin la línea no hay qué buscar
        raise NotUnderstood(text.count("\n", 0, odd.start()))
    document = 0
    levels: List[Level] = []
    # Adentro de un texto de varias líneas: la sangría de su clave, la suya, y si es segura
    text_in: Optional[Tuple[int, int, bool]] = None
    lines, after = text.split("\n"), 0  # y la que sigue al último valor que se juntó
    for number, body in enumerate(lines):
        if number < after:
            continue
        line = body.lstrip(" ")
        indent = len(body) - len(line)
        if text_in and (not line or indent > text_in[0]):
            above, margin, is_sure = text_in
            if line and indent < margin:  # para YAML ya no es de ese texto
                raise NotUnderstood(number)
            text_in = above, margin if is_sure else max(margin, indent), is_sure or bool(line)
            continue
        text_in = None
        if not line or line[0] == "#":
            continue
        if body == "---":
            document, levels = document + 1, []
            continue
        try:
            if len(line) > MAX_LINE:
                raise Limit("tiene una línea demasiado larga")
            if "\t" in line or body.startswith(("--- ", "... ")):  # empieza o termina un documento
                raise NotUnderstood()
            while levels and levels[-1].indent > indent:
                levels.pop()
            top = levels[-1] if levels else None
            is_item = line.startswith("- ")
            if is_item or (top and top.is_long and top.indent == indent and line.startswith(": ")):
                if not top or not top.is_open or is_item and top.is_long or top.inside not in (None, (indent, is_item)):
                    raise NotUnderstood()
                top.is_long, top.inside = False, (indent, is_item)
                line = line[2:].lstrip(" ")
                indent = len(body) - len(line)
                path = top.path + (top.last,) + (("-",) if is_item else ())
                top = Level(indent, path)
                pair = _split_key(line) if line else None
                if not pair:
                    yield from ((document, path + inside, value) for inside, value in _in_line(line))
                    continue
                levels.append(top)
            elif top and indent > top.indent:
                if not top.is_open or top.is_long or top.inside:
                    raise NotUnderstood()
                top.inside = (indent, False)
                top = Level(indent, top.path + (top.last,))
                levels.append(top)
            elif not top:
                if indent:
                    raise NotUnderstood()
                top = Level(0, ())
                levels.append(top)
            is_long = line.startswith("? ")
            pair = (_scalar(line[2:].strip(" ")), "") if is_long else _split_key(line)
            if not pair or top.is_long or pair[0] in top.keys or pair[0][:1] in ('"', ""):
                raise NotUnderstood()
            top.last, value = pair
            top.keys.add(top.last)
            if not value and not is_long and top.path:  # arriba del todo, pnpm no escribe tablas en una línea ni textos largos
                value, after = _below(lines, number + 1, top.indent)
                number += bool(value)  # si no se entiende, se dice la línea donde empieza
                if "\t" in value or " \n" in value + "\n":  # js-yaml 4.1 deja los espacios que hay antes de un salto
                    raise NotUnderstood()
            top.is_long, top.inside, top.is_open = is_long, None, value[:1] in ("", "#")
            path = top.path + (top.last,)
            if BLOCK.fullmatch(value):
                extra = re.search(r"\d", value)
                text_in = top.indent, top.indent + int(extra[0]) if extra else 0, bool(extra)
                yield document, path, "…"
            else:
                yield from ((document, path + inside, one) for inside, one in _in_line(value))
        except NotUnderstood as error:
            raise NotUnderstood(number) from error
