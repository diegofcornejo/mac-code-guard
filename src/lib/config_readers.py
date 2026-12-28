"""Las opciones que protegen a la persona, y cómo se leen en los archivos de npm (.npmrc), pnpm y yarn 4 (YAML), bun (TOML) y
yarn 1 (.yarnrc).

Las usan la instalación, la sección 10 de la vigilancia y npm-guard, para que los tres entiendan lo mismo.

Cada lector da el valor que usaría el programa y el lugar exacto donde está, para cambiar solo eso. No entiende todo lo
que permite cada formato: lo que no es una forma común se rechaza con NotUnderstood, y el archivo no se toca.
"""
import json
import os
import re
import stat
from functools import partial
from typing import Callable, Dict, Iterator, List, NamedTuple, Optional, Sequence, Tuple

MAX_FILE = 1024 * 1024  # lo mismo que lee el resto de la vigilancia: READ_LIMIT de common.zsh

FILES = {  # dentro del HOME
    "npm": ".npmrc", "pnpm": "Library/Preferences/pnpm/config.yaml", "bun": ".bunfig.toml", "yarn": ".yarnrc.yml",
}

ALLOW_SCRIPTS = "allow-scripts"
NPM_BEFORE = "before"  # una fecha, que en el mismo archivo le gana a min-release-age
PNPM_STRICT = "minimumReleaseAgeStrict"  # si no es «true» y ninguna versión cumple la espera, pnpm instala una igual
# Con otro valor pueden correr los scripts de cualquier paquete, diga lo que diga strict-allow-scripts. Se compara con el
# seguro porque el otro se puede escribir de muchas formas: npm toma por verdadero casi todo.
NPM_SAFE = {"ignore-scripts": "true", "dangerously-allow-all-scripts": "false"}
YARN_APPROVED = "npmPreapprovedPackages"  # los paquetes que no esperan
OTHER = "otro registro"  # cuando no se sabe de quién es una dirección
TOO_DEEP = "tiene demasiadas tablas, una adentro de otra"


class Setting(NamedTuple):
    """Una opción nuestra. Un valor que no es ni suficiente ni más débil no se entiende, y no se toca."""

    name: str
    value: str
    weaker: Tuple[str, ...] = ()
    stricter: Tuple[str, ...] = ()
    separator: str = ""  # el que puede ir entre las cifras: 604_800

    def number(self, value: str) -> Optional[int]:
        """El número que lee el programa. None si no es uno."""
        if self.separator and re.fullmatch(f"[0-9]+({self.separator}[0-9]+)*", value):
            value = value.replace(self.separator, "")
        return int(value) if re.fullmatch("[0-9]{1,15}", value) else None

    def is_enough(self, value: str) -> bool:
        return value == self.value or value in self.stricter or self._difference(value) >= 0

    def is_weaker(self, value: str) -> bool:
        return value in self.weaker or self._difference(value) < 0

    def _difference(self, value: str) -> float:
        """Cuánto más es que el nuestro. Si no es un número es NaN, que no es ni mayor ni menor que nada."""
        ours, number = self.number(self.value), self.number(value)
        return float("nan") if ours is None or number is None else number - ours


SETTINGS: Dict[str, Tuple[Setting, ...]] = {
    "npm": (
        Setting("min-release-age", "7"),
        Setting("strict-allow-scripts", "true", weaker=("false", "null", "")),
        Setting("allow-git", "root", weaker=("all",), stricter=("none",)),
        Setting("allow-remote", "root", weaker=("all",), stricter=("none",)),
    ),
    "pnpm": (Setting("minimumReleaseAge", "10080"),),
    "bun": (Setting("minimumReleaseAge", "604800", separator="_"),),
    # Desde yarn 4.10. En minutos, y sin letra: la 4.10 lee 7d como 7 minutos.
    "yarn": (Setting("npmMinimalAgeGate", "10080"), Setting("enableScripts", "false", weaker=("true",))),
    "zshrc": (),
}
PER_DAY = {"npm": 1, "pnpm": 1440, "bun": 86400, "yarn": 1440}  # en qué unidad se escribe la espera


def settings(part: str, days: int = 7) -> Tuple[Setting, ...]:
    """Las de ese programa, con la espera que se eligió. La espera es siempre la primera."""
    if not SETTINGS[part]:
        return ()
    wait, *others = SETTINGS[part]
    return (wait._replace(value=str(days * PER_DAY[part])), *others)


class Problem(Exception):
    """No se puede usar el archivo. El mensaje se lee después de su nombre."""


class Unreadable(Problem):
    """No se puede abrir, casi siempre por falta de permiso."""


class Limit(Problem):
    """Pasa un límite de estos programas, y quien usa el archivo puede leerlo igual."""


class NotUnderstood(Problem):
    def __init__(self, index: Optional[int] = None, why: str = "no se entiende cómo está escrito") -> None:
        super().__init__(why + ("" if index is None else f" (línea {index + 1})"))


# --- Las líneas de un archivo ---


class File(NamedTuple):
    path: str  # donde está de verdad: puede ser un enlace
    content: Optional[bytes]  # None si no existe
    info: Optional[os.stat_result]


def read_file(path: str, limit: Optional[int] = None) -> File:
    limit = limit or MAX_FILE
    target = os.path.realpath(path)
    try:
        fd = os.open(target, os.O_RDONLY | os.O_NONBLOCK)  # sin O_NONBLOCK, una tubería se quedaría esperando
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            os.close(fd)
            raise Problem("no es un archivo normal")
        with os.fdopen(fd, "rb") as file:
            content = file.read(limit + 1)
    except FileNotFoundError:
        return File(target, None, None)
    except OSError as error:
        raise Unreadable("no se puede leer") from error
    if len(content) > limit:
        raise Limit("es demasiado grande")
    return File(target, content, info)


def once(pairs: List[Tuple[str, object]]) -> Dict[str, object]:
    """Con un nombre repetido, cada programa puede quedarse con un valor distinto."""
    found = dict(pairs)
    if len(found) < len(pairs) and any(found[name] != value for name, value in pairs):
        raise ValueError
    return found


class Number(str):
    """Un número, como está escrito. No es del mismo tipo que un texto, para no confundirlos."""


def refuse(_: str) -> None:
    raise ValueError


def parse_json(text: str) -> object:
    """Los números quedan como texto: convertir uno enorme tardaría minutos. NaN e Infinity no son de JSON."""
    try:
        return json.loads(text, parse_int=Number, parse_float=Number, parse_constant=refuse, object_pairs_hook=once)
    except RecursionError as error:
        raise Limit(TOO_DEEP) from error
    except ValueError as error:
        raise NotUnderstood() from error


def text_of(content: bytes) -> str:
    try:
        return content.decode("utf-8-sig")
    except ValueError as error:
        raise NotUnderstood() from error


def read_json(path: str) -> object:
    """Lo que dice ese archivo. None si no existe."""
    content = read_file(path).content
    return None if content is None else parse_json(text_of(content))


class Place(NamedTuple):
    """Dónde está escrito un valor."""

    line: int
    start: int
    end: int


class Document:
    """Las líneas de un archivo, cada una con su final. Los bytes que no son texto salen como entraron."""

    def __init__(self, content: bytes) -> None:
        text = content.decode("utf-8", "surrogateescape")
        self.mark = "\ufeff" if text.startswith("\ufeff") else ""
        self.lines: List[str] = re.findall(r"[^\n]*\n|[^\n]+", text[len(self.mark):])
        self.eol = "\r\n" if self.lines and self.lines[0].endswith("\r\n") else "\n"
        self.closed_last_line = False  # si hubo que ponerle final a la última

    def content(self) -> bytes:
        return (self.mark + "".join(self.lines)).encode("utf-8", "surrogateescape")

    def bodies(self) -> List[str]:
        return [line.rstrip("\r\n") for line in self.lines]

    def value(self, place: Place) -> str:
        return self.lines[place.line][place.start:place.end]

    def replace(self, place: Place, value: str) -> None:
        line = self.lines[place.line]
        self.lines[place.line] = line[:place.start] + value + line[place.end:]

    def insert(self, index: int, lines: Sequence[str]) -> None:
        if lines and index and not self.lines[index - 1].endswith("\n"):
            self.lines[index - 1] += self.eol
            self.closed_last_line = True
        self.lines[index:index] = [line + self.eol for line in lines]

    def delete(self, indexes: Sequence[int], reopen_last_line: bool) -> None:
        """Con `reopen_last_line`, si se va la última, la que queda de última pierde su final."""
        had_last = len(self.lines) - 1 in indexes
        for index in sorted(indexes, reverse=True):
            del self.lines[index]
        if had_last and reopen_last_line and self.lines:
            self.lines[-1] = self.lines[-1].rstrip("\r\n")


# --- Los valores que no son una sola palabra ---

# Una tabla sencilla: «nombre: valor» en YAML y «nombre = "valor"» en TOML, uno por línea, o entre comas si está entre llaves.
# El nombre puede llevar versiones, como nx@21.6.4 || 21.6.5. Cada formato tiene sus signos: en YAML, un = o un # sin un espacio
# antes son parte de la palabra. En TOML, cuando llega aquí, los comentarios ya no están.
NAME = r"""(?:(["'])(?P<quoted>@?[\w./-]+(?:@[^"'\\\n]+)?)\1|(?P<name>[\w-]+|[\w.-]+@[\w.^~+-]+(?:[ ]\|\|[ ][\w.^~+-]+)*))"""
TEXT = r"""(?P<value>"[^"\\\n]*"|'[^'\n]*'|\{[^{}]*\}|"""
YAML_WORD = r"""(?![#&*!|>%@`?:]|-(?:[\s,]|\Z))[^\s"'{}\[\],]+(?<!:))"""
# Un comentario termina en su línea: si la llave que cierra está en uno, para YAML la tabla sigue en las de abajo
GAP = r"(?:[ \t\n]|(?<=[ \t\n])\#[^\n]*\n)*"
PAIRS = {  # por programa, el de un bloque, que va en su línea, y el de una tabla entre llaves
    "pnpm": (
        re.compile(rf"[ \t\n]*(?!-[ \t]){NAME}[ \t]*:[ \t]+{TEXT}{YAML_WORD}[ \t]*(?:(?<=[ \t])\#[^\n]*)?(?:\n|\Z)"),
        re.compile(rf"{GAP}(?!-[ \t]){NAME}[ \t]*:(?(quoted)|(?=[ \t\n])){GAP}{TEXT}{YAML_WORD}{GAP}(?:,{GAP}|\Z)")),
    "bun": (
        re.compile(rf"[ \t\n]*{NAME}[ \t]*=[ \t]*{TEXT}[\w.:+-]+)[ \t]*(?:\n|\Z)"),
        re.compile(rf"[ \t\n]*{NAME}[ \t]*=[ \t]*{TEXT}[\w.:+-]+)[ \t\n]*(?:,[ \t\n]*|\Z)")),
}
PAIRS["yarn"] = PAIRS["pnpm"]  # los dos escriben YAML


def pairs_in(text: str, part: str) -> Optional[Dict[str, str]]:
    """Los valores de un bloque o una tabla sencilla, como están escritos en el archivo de ese programa. None si hay algo más, o
    un nombre repetido. En .npmrc no hay tablas."""
    is_table = text.startswith("{") and text.endswith("}")
    text = text[1:-1] if is_table else text
    found: Dict[str, str] = {}
    position = 0 if text.strip(" \t\n") else len(text)
    while position < len(text):
        pair = PAIRS[part][is_table].match(text, position) if part in PAIRS else None
        name = pair and (pair["quoted"] or pair["name"])
        if not name or name in found or pair["value"][0] == "{" and pairs_in(pair["value"], part) is None:
            return None
        found[name] = pair["value"]
        position = pair.end()
    return found


# Un elemento de una lista de YAML: en su línea, o entre comas si está entre corchetes.
ITEMS = (
    re.compile(rf"-[ \t]+{TEXT}{YAML_WORD}[ \t]*(?:(?<=[ \t])\#[^\n]*)?(?:\n|\Z)"),
    re.compile(rf"[ \t]*{TEXT}{YAML_WORD}[ \t]*(?:,[ \t]*|\Z)"),
)


def items_in(text: str) -> Optional[List[str]]:
    """Los de una lista sencilla de YAML, sin comillas. None si hay algo más."""
    is_inline = text.startswith("[") and text.endswith("]")
    text = text[1:-1] if is_inline else text
    found: List[str] = []
    position = 0 if text.strip(" \t") else len(text)
    while position < len(text):
        item = ITEMS[is_inline].match(text, position)
        if not item:
            return None
        found.append(bare(item["value"]))
        position = item.end()
    return found


def bare(value: str) -> str:
    """Sin comillas. En YAML quedan, y en .npmrc ya no están."""
    return value[1:-1] if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'" else value


# --- Qué dice cada formato ---


class Entry(NamedTuple):
    value: Optional[str]  # None si está escrita de una forma que no se entiende
    place: Optional[Place]  # None si no es una de las nuestras: su valor puede ocupar varias líneas


def dashed(name: str) -> str:
    """Como en npm: minimumReleaseAge es minimum-release-age."""
    return re.sub("[A-Z]", lambda letter: "-" + letter[0].lower(), name)


def add_blocks(layout: "Layout", blocks: Dict[str, List[str]]) -> None:
    layout.found.update((name, Entry("\n".join(lines).strip(" \t\n"), None)) for name, lines in blocks.items())
    if len(set(map(dashed, layout.found))) < len(layout.found):  # escrita de las dos formas: no se sabe cuál vale
        raise NotUnderstood()


class Layout:
    """Lo que importa de un archivo: el valor que vale de cada opción y dónde va una línea nuestra."""

    def __init__(self, end: int) -> None:
        self.found: Dict[str, Entry] = {}
        self.insert_at = end
        # npm: dónde están los nombres de allow-scripts. None si no se entienden.
        self.scripts: Optional[List[Place]] = []
        self.has_script_list = False  # escrita como allow-scripts[]=…, que se junta en vez de reemplazarse
        self.lists: Dict[str, List[str]] = {}  # npm: lo que juntan las demás que están escritas así
        self.outside: Dict[str, None] = {}  # bun: lo que no es de [install]
        # bun: la línea de [install] y cuántas opciones tiene.
        self.header: Optional[int] = None
        self.header_options = 0


JS_LINE_END = "\u2028\u2029"
JS_SPACE = " \t\v\f\u00a0\u1680\u202f\u205f\u3000\ufeff" + JS_LINE_END + "".join(map(chr, range(0x2000, 0x200B)))


def trimmed(line: int, body: str, start: int, end: int, spaces: str = " \t") -> Place:
    """Ese pedazo de la línea, sin los espacios de los lados."""
    text = body[start:end]
    return Place(line, start + len(text) - len(text.lstrip(spaces)), max(start, start + len(text.rstrip(spaces))))


def parse_npmrc(document: Document) -> Layout:
    """Como el paquete ini de npm: gana la última línea, y desde la primera [sección] ninguna línea es una opción de npm. El
    título sí: [force], o [force.x], es la opción force con una tabla adentro, y para npm está puesta."""
    layout = Layout(len(document.lines))
    titles: List[str] = []
    scripts: List[Tuple[str, Optional[Place]]] = []
    written: Dict[str, List[str]] = {}
    for index, body in enumerate(document.bodies()):
        title = re.fullmatch(rf"\[([^\]]*)\][{JS_SPACE}]*", body)  # con algo más en la línea, npm no la toma como sección
        if title and document.mark and index == 0:  # ni con la marca invisible del comienzo: lo de abajo sí vale
            raise NotUnderstood(index)
        if titles and not title:
            continue
        key, equal, _ = (title[1].partition(".")[0], "", "") if title else body.partition("=")
        name = re.split("[;#]", key)[0].strip(JS_SPACE + "\"'")
        if not name.startswith("//") and ("${" in name or "\\" in name):  # npm lo cambia: puede ser cualquiera
            raise NotUnderstood(index)
        if title:
            layout.insert_at = layout.insert_at if titles else index
            titles.append(name)
        if title or not name:
            continue
        if set(body) & set(JS_LINE_END):  # npm no lee la línea que tiene uno en su valor
            raise NotUnderstood(index)
        place = _npm_value(index, body, len(key) + 1) if equal else None
        written.setdefault(name[:-2] if name.endswith("[]") else name, []).append(document.value(place) if place else "")
        place = place if key.strip(JS_SPACE) == name else None
        value = document.value(place) if place else None if equal else "true"  # una clave sola vale «true»
        layout.found[name] = Entry(value, place)
        if name in (ALLOW_SCRIPTS, ALLOW_SCRIPTS + "[]"):
            scripts.append((name, place))
    for name in [name[:-2] for name in layout.found if name.endswith("[]")]:
        layout.found[name] = Entry(None, None)
        layout.lists[name] = written[name]

    layout.found.update((name, Entry(None, None)) for name in titles if name)

    lists = [number for number, (name, _) in enumerate(scripts) if name != ALLOW_SCRIPTS]
    layout.has_script_list = bool(lists)
    # Si hay una lista, cuentan también la línea de antes y las de después.
    places = [place for _, place in (scripts[max(lists[0] - 1, 0):] if lists else scripts[-1:])]
    known = [place for place in places if place and not set(document.value(place)) & set("\\$\"'")]
    layout.scripts = known if len(known) == len(places) and ALLOW_SCRIPTS not in titles else None
    return layout


def _npm_value(line: int, body: str, start: int) -> Place:
    place = trimmed(line, body, start, len(body), JS_SPACE)
    text = body[place.start:place.end]
    if len(text) > 1 and text[0] == text[-1] and text[0] in "\"'":
        return Place(line, place.start + 1, place.end - 1)
    return trimmed(line, body, place.start, place.start + len(re.split("[;#]", text)[0]), JS_SPACE)


# Con qué empieza una palabra sin comillas. Con otro signo no se entiende: después de algunos también puede empezar un texto.
YAML_SIGNS = r"\w./$^+~*()<=;\\\x80-\U0010ffff"
YAML_START = rf"(?:[{YAML_SIGNS}]|[-:?](?=[^ \t]))"
YAML_WORD_START = re.compile(YAML_START)
# Adentro de una lista o una tabla, y dónde termina ahí. Las comillas que tiene en medio son parte de ella.
YAML_INNER_WORD = re.compile(f"[{YAML_SIGNS}]|[-:](?=[-:{YAML_SIGNS}])")
YAML_WORD_END = re.compile(r"[\[\]{},]|:(?=[ \t\[\]{},]|$)|(?<=[ \t])#")
# Lo que va antes del valor en una línea: que es de una lista, y su nombre.
YAML_DASHES = re.compile(r" *(?:-[ \t]+){0,9}")  # sin un límite, gastaría 80 veces el tamaño de la línea
YAML_NAME = re.compile(YAML_START + r".*?:(?=[ \t]|$)")
YAML_COLON = re.compile(r"[ \t]*:(?=[ \t]|$)")  # después de un nombre entre comillas
YAML_COMMENT = re.compile(r"(?<![^ \t])#")
YAML_REST = re.compile(r"[ \t]*(?:$|(?<=[ \t])#)")  # después de algo que se cierra
YAML_TEXT_END = {'"': re.compile(r'\\.|"'), "'": re.compile("''|'")}
YAML_LONG_TEXT = re.compile("[|>][+-]?[1-9]?[+-]?")  # el texto son las líneas de abajo con más sangría
YAML_PAIRS = {"[": "]", "{": "}"}
# Adentro de una lista o una tabla, qué signos puede haber después de cada uno, y después de una palabra o un texto («»).
YAML_AFTER = {"[": "[{]", "{": "[{}", ",": "[{]}", ":": "[{,]}", "": ":,]}", "]": ",]}", "}": ",]}"}


def text_end(line: str, start: int) -> Optional[int]:
    """Dónde termina el texto entre comillas que empieza ahí. None si no termina en esa línea."""
    ends = YAML_TEXT_END[line[start]].finditer(line, start + 1)
    return next((end.end() for end in ends if end[0] == line[start]), None)


def flow_end(line: str, start: int) -> Optional[int]:
    """Dónde termina la lista o la tabla que empieza ahí. None si no termina en esa línea, o si no se entiende."""
    missing: List[str] = []  # lo que falta cerrar
    before, end = ":", start
    while end < len(line):
        sign = line[end]
        if sign in " \t":
            end += 1
        elif sign in YAML_AFTER[before]:
            if sign in YAML_PAIRS:
                missing.append(YAML_PAIRS[sign])
            elif sign in "]}" and missing.pop() != sign:
                return None
            before, end = sign, end + 1
            if not missing:
                return end
        elif before not in ("[", "{", ",", ":"):
            return None
        else:
            word_end = YAML_INNER_WORD.match(line, end) and YAML_WORD_END.search(line, end + 1)
            found = text_end(line, end) if sign in YAML_TEXT_END else word_end.start() if word_end else None
            if not found:
                return None
            before, end = "", found
    return None


def yaml_value(line: str) -> Optional[Tuple[int, int, int]]:
    """De qué columna cuelga el valor de esa línea, y desde dónde y hasta dónde va, sin su comentario.

    None si queda algo abierto: un texto, una lista o una tabla siguen en las líneas de abajo aunque no tengan sangría, y una de
    esas líneas puede parecer una opción. Tampoco se entiende un guion sin nada detrás: para js-yaml, lo que sigue con menos
    sangría es de la misma lista, y un texto de varias líneas termina antes de lo que parece.
    """
    start = YAML_DASHES.match(line).end()
    column = line.rfind("-", 0, start)
    if line[start:start + 1] in YAML_TEXT_END:
        name = YAML_COLON.match(line, text_end(line, start) or len(line))
    else:
        name = YAML_NAME.match(line, start)
        name = None if name and YAML_COMMENT.search(name[0]) else name
    if name:
        column, start = start, name.end()
    first = len(line) - len(line[start:].lstrip(" \t"))
    if line.startswith(("[", "{", '"', "'"), first):
        end = (flow_end if line[first] in YAML_PAIRS else text_end)(line, first)
        return (column, start, end) if end and YAML_REST.match(line, end) else None
    comment = YAML_COMMENT.search(line, start)
    end = comment.start() if comment else len(line)
    value = line[first:end].rstrip(" \t")
    fits = YAML_WORD_START.match(value) or YAML_LONG_TEXT.fullmatch(value) if value else name
    return (column, start, end) if fits else None


# Lo que empieza con «- » es de una lista, y con *, & o ! es otra cosa.
YAML_KEY = re.compile(r"""("[^"\\]*"|'[^']*'|[\w./$^+]|-(?![ \t]|--))[^:#"'\[\]{}]*:(?=[ \t]|$)""")
# Un archivo que empieza con comentarios y este, yarn lo lee con la gramática vieja de yarn.lock y no como YAML
YARN_OLD_HEAD = re.compile("#[\\s\ufeff]+yarn[\\s\ufeff]+lockfile[\\s\ufeff]+v1", re.I)


def old_head(document: Document) -> Optional[int]:
    """En qué línea está ese comentario. None si no lo tiene."""
    for index, body in enumerate(document.bodies()):
        if not body.startswith("#"):
            return None
        if YARN_OLD_HEAD.fullmatch(body):
            return index
    return None


# Las que cambian qué yarn corre, la espera, el registro o los scripts. En npm-guard, los nombres van con guiones: escrita
# así, una se confundiría con la de verdad, y yarn no la conoce.
YARN_SCOPES = "npmScopes"
# Por dónde pasa lo que se descarga, y en quién se confía
YARN_WAYS = ("httpProxy", "httpsProxy", "networkSettings", "httpsCaFilePath", "caFilePath", "httpsCertFilePath",
             "httpsKeyFilePath", "unsafeHttpWhitelist", "enableStrictSsl")
YARN_NAMES = {name.lower(): name for name in (
    "npmMinimalAgeGate", "enableScripts", YARN_APPROVED, "npmRegistryServer", YARN_SCOPES, "yarnPath", "ignorePath", "plugins",
    "defaultProtocol", "globalFolder", *YARN_WAYS,
)}
YAML_INNER_KEY = re.compile(r"""(?<![\w-])([\w-]+)(?:["'][ \t]*:|[ \t]*:(?=[][{}, \t\n]|$))""")
# Así quedan en npm-guard la opción de un scope (@empresa:registry), la que está en otra (plugins.path) y lo de una lista. Las
# que empiezan con -- son de yarn 1, y pueden tener un punto.
MADE_UP = re.compile("-|(?!--).*[@:.].*", re.S)


def is_misspelled(name: str) -> bool:
    """Si es una de esas con guiones o con otras mayúsculas, o un nombre que solo pone npm-guard."""
    return bool(MADE_UP.fullmatch(name)) or YARN_NAMES.get(re.sub("[-_]", "", name).lower(), name) != name


def _has_misspelled(scopes: Sequence[str]) -> bool:
    """Lo mismo, con las líneas de npmScopes, sin sus comentarios. Ahí npm-guard le dice registry a npmRegistryServer: solo se
    puede llamar así un scope."""
    spaces = [len(line) - len(line.lstrip(" ")) for line in scopes]
    for line, depth in zip(scopes, spaces):
        _, start, end = yaml_value(line) or (0, 0, len(line))
        is_scope = spaces[1:2] == [depth] and bare(line[depth:start].rstrip(": \t")) == "registry"
        names = YAML_INNER_KEY.findall(line, start if is_scope else 0, end)
        if any(name == "registry" or is_misspelled(name) for name in names):
            return True
    return False


def parse_yaml(document: Document, part: str) -> Layout:
    """Solo un mapa sencillo, de una opción por línea. Lo que tiene sangría es parte de otra opción."""
    layout = Layout(len(document.lines))
    has_start = has_options = False
    may_have_list = False  # la última opción no tiene valor en su línea: puede seguir una lista sin sangría
    ours = [setting.name for setting in SETTINGS[part]]
    others: Dict[str, List[str]] = {}
    scopes: List[str] = []  # las líneas de npmScopes, enteras
    name = ""
    lines: Optional[List[str]] = []  # las de la última opción. None si es una nuestra, que cabe en la suya
    text_from = 0  # con cuánta sangría sigue siendo parte de un texto de varias líneas. 0 si no hay ninguno
    if part == "yarn" and old_head(document) is not None:
        raise NotUnderstood(old_head(document))
    for index, body in enumerate(document.bodies()):
        if set(body) & set("\x85" + JS_LINE_END):  # para algunos lectores terminan la línea
            raise NotUnderstood(index)
        if document.mark and re.match(" [^ ]", body):  # con la marca, la primera opción también queda un espacio adentro
            raise NotUnderstood(index)
        spaces = len(body) - len(body.lstrip(" "))
        if spaces < min(text_from, len(body)):  # una línea vacía no lo termina
            if not body.strip(" \t"):  # con un tabulador sí, y para la biblioteca yaml la siguiente pierde su sangría
                raise NotUnderstood(index)
            text_from = 0
        if re.match(r"[ \t]*(#|$)", body):
            continue
        if body == "---" and not (has_start or has_options):
            has_start = True
            continue
        if not text_from:
            found = yaml_value(body)
            if not found:
                raise NotUnderstood(index)
            column, start, end = found
            value = trimmed(index, body, start, end)
            if YAML_LONG_TEXT.fullmatch(document.value(value)):
                text_from = column + 1
        key = YAML_KEY.match(body)
        if key:
            written = key[0][:-1].strip(" \t")
            name = bare(written)
            if part == "yarn" and is_misspelled(name):
                raise NotUnderstood(index)
            if name in ours:
                if written != name or name in layout.found:
                    raise NotUnderstood(index)
                if part == "yarn" and bare(document.value(value)) != document.value(value):  # para yarn todo es texto
                    value = Place(index, value.start + 1, value.end - 1)
                layout.found[name] = Entry(document.value(value), value)
                lines = None
            else:
                lines = others.setdefault(name, [])
                lines.append(document.value(value))
            may_have_list = value.start == value.end
            has_options = True
        elif not has_options or lines is None or re.match(r" *\t", body) or not (
            body.startswith(" ") or (may_have_list and re.match(r"-( |$)", body))
        ):
            raise NotUnderstood(index)
        else:
            lines.append(body.strip(" \t"))
        scopes += [body] if name == YARN_SCOPES else []
    if part == "yarn" and _has_misspelled(scopes):
        raise NotUnderstood()
    add_blocks(layout, others)
    return layout


TOML_TOKEN = re.compile(r""""{3}|'{3}|#[^\n]*|["'\[\]{}\n]|[^"'\[\]{}\n#]+""")
# Dónde puede terminar cada tipo de texto. Se busca así porque un solo patrón gastaría 300 veces el tamaño del texto.
TOML_STRING_END = {
    '"""': re.compile(r'\\.|"""', re.S), "'''": re.compile("'''"), '"': re.compile(r'\\.|["\n]'), "'": re.compile(r"['\n]"),
}


def toml_tokens(text: str) -> Iterator[Tuple[str, int]]:
    """Cada pieza con la línea donde empieza. Un texto entre comillas es una sola, aunque ocupe varias líneas."""
    position = line = 0
    while position < len(text):
        found = TOML_TOKEN.match(text, position)
        start, position = position, found.end()
        if found[0] in TOML_STRING_END:
            ends = TOML_STRING_END[found[0]].finditer(text, position)
            end = next((end for end in ends if not end[0].startswith("\\")), None)
            if not end or end[0] != found[0]:
                raise NotUnderstood(line)
            position = end.end()
        token = text[start:position]
        yield token, line
        line += token.count("\n")


def toml_statements(text: str) -> Iterator[Tuple[int, str]]:
    """Cada orden sin sus comentarios, con la línea donde empieza. Una lista puede ocupar varias."""
    start = depth = 0
    parts: List[str] = []
    for token, line in toml_tokens(text + "\n"):
        if token == "\n" and not depth:
            if parts:
                yield start, "".join(parts).strip()
            parts = []
        elif token in "]}" and not depth:
            raise NotUnderstood(line)
        elif not token.startswith("#") and (parts or not token.isspace()):
            start = start if parts else line
            depth += (token in "[{") - (token in "]}")
            parts.append(token)
    if depth:
        raise NotUnderstood(start)


def parse_toml(document: Document) -> Layout:
    """Lo que hay en [install]. Lo de [install.scopes] cuenta como una opción más, `scopes`."""
    layout = Layout(len(document.lines))
    name = "minimumReleaseAge"
    section = ""
    others: Dict[str, List[str]] = {}
    first_child: Optional[int] = None
    for index, statement in toml_statements("".join(document.lines)):
        is_header = statement.startswith("[")
        path, _, text = (statement.strip("[]"), "", "") if is_header else statement.partition("=")
        keys = [key.strip() for key in path.split(".")]
        plain = [key.strip("\"'") for key in keys]
        if "\\" in path and (is_header or section.split(".")[0] in ("", "install")):  # puede ser cualquier nombre
            raise NotUnderstood(index)
        if is_header:
            section = ".".join(plain)
            if section == "install":
                if keys != ["install"] or statement.startswith("[[") or layout.header is not None:
                    raise NotUnderstood(index)
                layout.header = index
            elif plain[0] == "install":
                first_child = index if first_child is None else first_child
                others.setdefault(plain[1], []).append(".".join(plain[2:]))
            else:
                layout.outside[plain[0]] = None
        elif not section and plain[0] == "install":  # install.x = … e install = {…}
            raise NotUnderstood(index)
        elif section == "install":
            layout.header_options += 1
            if plain[0] == name:
                if keys != [name] or name in layout.found:
                    raise NotUnderstood(index)
                body = document.lines[index].rstrip("\r\n")
                value = trimmed(index, body, body.index("=") + 1, len(body.partition("#")[0]))
                layout.found[name] = Entry(document.value(value), value)
            else:
                rest = ".".join(plain[1:])
                others.setdefault(plain[0], []).append(f"{rest} ={text}" if rest else text)
        elif section.startswith("install."):
            others[section.split(".")[1]].append(statement)
        elif not section:
            layout.outside[plain[0]] = None
    add_blocks(layout, others)
    if layout.header is not None:
        layout.insert_at = layout.header + 1
    elif first_child is not None:
        layout.insert_at = first_child
    return layout


# Una línea de .yarnrc: «nombre valor», con dos puntos o sin ellos. Un texto sin comillas no puede tener dos puntos, comas ni
# espacios. yarn toma por un sí o un no lo que empieza así, y por un número lo que empieza con uno.
YARNRC_TEXT = r'"[^"\\\x00-\x1f\x7f-\x9f\u2028\u2029]*"|(?!true|false)[a-zA-Z/.-][\w/.@~+-]*'
YARNRC_COMMENT = r" *(?:(?<= )#.*)?"
YARNRC_LINE = re.compile(
    rf"(?P<name>{YARNRC_TEXT})(?: *:)?(?:(?<=[\":]) *| +)(?P<value>{YARNRC_TEXT}|true|false|[0-9]+){YARNRC_COMMENT}", re.A)
YARNRC_BLOCK = re.compile(rf"(?P<name>{YARNRC_TEXT}) *:{YARNRC_COMMENT}", re.A)


def parse_yarnrc(document: Document) -> Layout:
    """Como yarn 1, que lee .yarnrc con la gramática de su yarn.lock: gana la última línea. Lo de un bloque sale como
    bloque.nombre, y el bloque solo, sin valor.

    Solo lo que escribe yarn y poco más. Con otra sangría, yarn deja de leer sin decir nada, y con lo que no entiende prueba
    si es YAML. Un texto que parece un sí, un no o un número queda con sus comillas: para yarn no es lo mismo.
    """
    layout = Layout(len(document.lines))
    block: Optional[str] = None
    for index, body in enumerate(document.bodies()):
        if not body or body.startswith("#"):
            block = None  # para yarn, el bloque termina ahí
            continue
        is_inside = block is not None and body.startswith("  ")
        text = body[2:] if is_inside else body
        if is_inside and text.startswith("#"):
            continue
        pair, header = YARNRC_LINE.fullmatch(text), YARNRC_BLOCK.fullmatch(text)
        name = bare((pair or header)["name"]) if pair or header else ""
        # Un bloque reemplaza todo lo que ese nombre tenía antes, y al revés
        if not name or header and (is_inside or name in layout.found) or (
                pair and not is_inside and layout.found.get(name, Entry("", None)).value is None):
            raise NotUnderstood(index)
        if header:
            block, layout.found[name] = name, Entry(None, None)
            continue
        block = block if is_inside else None
        value = bare(pair["value"])
        is_plain = value == pair["value"] or not re.fullmatch("true|false|[0-9]+", value)
        layout.found[f"{block}.{name}" if is_inside else name] = Entry(value if is_plain else pair["value"], None)
    return layout


PARSERS: Dict[str, Callable[[Document], Layout]] = {
    "npm": parse_npmrc, "pnpm": partial(parse_yaml, part="pnpm"), "bun": parse_toml, "yarn": partial(parse_yaml, part="yarn"),
    "yarnrc": parse_yarnrc,
}


def parse(part: str, document: Document) -> Layout:
    for index, line in enumerate(document.lines):
        if "\0" in line or "\r" in line.replace("\r\n", ""):
            raise NotUnderstood(index)
    return PARSERS[part](document)


# yarn permite más signos en un nombre, como !x, a? y {a,b}: esos no se entienden.
APPROVED = re.compile(r"(?P<name>@?[\w.~*-]+(?:/[\w.~*-]+)?)(?:@.+)?", re.A)


def approves_everyone(layout: Layout) -> bool:
    """Si ~/.yarnrc.yml deja sin esperar a cualquier paquete, como con * o @*/*, o si no se entiende a cuáles."""
    if YARN_APPROVED not in layout.found:
        return False
    names = items_in(layout.found[YARN_APPROVED].value or "")
    found = [APPROVED.fullmatch(name) for name in names or ()]
    return names is None or not all(one and re.search("[A-Za-z0-9]", one["name"]) for one in found)
