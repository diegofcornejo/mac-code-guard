"""Los dominios a los que se conecta el código de un archivo, y qué se sabe de cada uno sin preguntarle a nadie.

El texto lo pudo escribir un atacante: solo se lee, y nada de aquí usa la red. No todo lo que tiene puntos es un dominio, y
casi siempre es código, como «rows.map». Por eso solo se toma lo que sigue a «https://» o a «//», y el valor de una clave
como «host». Un dominio armado por partes o en base64 no se ve.

Cuando no es seguro a qué nombre llega una dirección, salen todos los posibles, y solo cuenta el que el texto dice: a los
otros se los busca en las listas de malware, pero un «install.sh» que no es un sitio no debe terminar en un aviso.
"""
import json
import os
import re
import sys
import unicodedata
from bisect import bisect
from functools import lru_cache
from typing import Container, Dict, FrozenSet, Iterator, List, NamedTuple, Optional, Tuple

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "lib")]

import lists_store  # noqa: E402

DATA = os.path.join(HERE, "data")
# Las listas actualizadas desde la ventana: en lo instalado es $ROOT_DIR/etc/lists, dos carpetas arriba de data.
OVERLAY = os.path.join(os.path.dirname(os.path.dirname(DATA)), "etc", "lists")
MAX_NAME = 1000  # letras que se miran de cada nombre. En el DNS caben 253, pero algunas desaparecen al escribirlo ahí
# Cuántas veces su largo se puede leer un archivo. Uno normal no llega a 1, y una lista de direcciones cortas usa 3
MAX_WORK = 6
NAME_COST = 30  # mirar un nombre tarda como leer esas letras, por corto que sea
OTHER_COST = 5  # y una que no es ASCII, como estas
MAX_SUFFIX = 10  # partes del sufijo más largo. Hoy son 7, y tools/update-domains.py no acepta uno que no quepa

# Una letra escrita con su número: «\x2e», «\u002e», «\u{2e}» o «\U0000002e». Con dos barras, en un programa dentro de otro
ESCAPED = re.compile(
    r"(?<!\\)((?:\\\\){0,99}?)\\{1,2}"
    r"(?:x(H{2})|u(H{4})|u\{0{0,8}((?:10|H)?H{1,4})\}|U00((?:10|0H)H{4}))".replace("H", "[0-9a-fA-F]"))
# Los grupos que se repiten tienen un máximo: Python guarda algo por cada vuelta, y con 2 MB llenan la memoria.
# «https:», también dentro de otra dirección: %3A, o %253A si va dos veces. Con lo que sea delante, y con las barras que sean,
# que para los navegadores y Node valen igual
START = re.compile(
    r"(?:git\+)?(?:https?|wss?|ftps?|git|ssh)(?::|%(?:25){0,20}3a)"
    r"(?:(?:/|\\[/\\]){1,999}|(?P<encoded>(?:%(?:25){0,20}(?:2f|5c)){1,999}))"
    r"|(?:(?<=[\"'`(=])|(?<=[=(][\"'`])[^\S\n]+)\\?/\\?/"
    r"|(?:host(?:name)?|domain|server|origin|endpoint|url|uri|addr(?:ess)?|proxy|registry|gateway|api|base)"
    r"[\"'`]?\]?\s*[:=]\s*(?P<key>[\"'`])", re.I)
CLOSED = {quote: re.compile(rf"[^{quote}\n]*({quote}?)") for quote in "\"'`"}  # hasta la que cierra, si está en la misma línea
FLAT = r"[^{}\n]*"
BRACES = rf"\{{{FLAT}(?:\{{{FLAT}\}}{FLAT}){{0,20}}\}}"
VARIABLE = re.compile(rf"\$?{BRACES}|\$\w+")
NESTED = re.compile(r"%(?:25){1,20}")
CODED = re.compile(rb"%([0-9a-fA-F]{2})")
END = re.compile(r"[\s\"'`<>\\/?#]")
SERVER_END = re.compile(r"[\s<>\\/?#]")  # dentro de unas comillas, las otras son letras de la dirección
VALUE = re.compile(r"[^\x00-)+,/:-@\[-^`{-\x9f\s]+(?::[\d*]*)?")  # con un «*» donde había una variable
LETTERS = re.compile(r"[^\x00-,/:-@\[-^`{-\x9f\s]+")  # las de un nombre, y todas las que no son ASCII
# Lo que los navegadores y Node quitan de un nombre: las letras que no ocupan lugar, los saltos de línea y las tabulaciones
UNSEEN = re.compile("[\u00ad\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b-\u200d\u2060-\u2064\u206a-\u206f\u3164"
                    "\ufe00-\ufe0f\ufeff\uffa0\U0001bca0-\U0001bca3\U0001d173-\U0001d17a\U000e0100-\U000e01ef]")
REMOVED = re.compile(r"\\[nrt]|[\t\n\r]|\\(?=[\"'`.])")
# El punto, y las letras que se leen como uno o que lo tienen
DOTS = ".\u2024-\u2026\u2488-\u249b\u3002\u33c2\u33c7\u33d8\ufe12\ufe19\ufe30\ufe52\uff0e\uff61\U0001f100"
PIECE = re.compile(rf"(?:^|\*)([^*{DOTS}]*[{DOTS}][^*]*)")  # lo que va entre dos variables, si puede ser un dominio
LABEL = re.compile(r"[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?")
MAX_LABEL = 63
DIGITS = "abcdefghijklmnopqrstuvwxyz0123456789"
NAME = re.compile(rf"(?=.{{4,253}}\Z)(?:{LABEL.pattern}\.)+[a-z][a-z0-9-]*[a-z0-9]")
RESERVED = {"example.com", "example.net", "example.org", "example.edu", "arpa", "onion"}

COMMENT = re.compile(r"[^\S\n]*(//|/\*|\*(?=[\s*/])|<!--|#)")
MARKS = {"//", "/*", "*", "<!--", "#"}
CLOSES = {"/*": "*/", "*": "*/", "<!--": "-->"}
# En estos archivos, una línea que empieza con «#» es código
NOT_HASH = set(
    "js mjs cjs jsx ts tsx mts cts vue svelte astro html htm css scss sass less json json5 jsonc go rs java kt swift "
    "c h cc cpp cs php map flow svg xml".split())
NOT_SLASH = set("sh bash zsh fish command py pyi rb yml yaml toml".split())  # y en estos lo es la que empieza con «//»
DOCUMENTS = set("md mdx markdown rst txt adoc mdc".split())
DOCUMENT = re.compile(r"(?:licen[sc]e|copying|changelog|changes|history|readme|authors|contributors|notice|contributing"
                      r"|security|third.?party)")
LOCKS = {"package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml", "bun.lockb", "go.sum"}  # y los que terminan en .lock
TEST = re.compile(r"[._-](?:tests?|spec|stories|story|cy|e2e|bench|mock)\.[a-z0-9.]{1,40}\Z|\.snap\Z"
                  r"|\A(?:tests?|spec)\.[a-z]+\Z")
GENERATED = (".map", ".d.ts", ".d.mts", ".d.cts", ".js.flow")
ASIDE = set(
    "test tests __tests__ spec specs e2e __mocks__ mocks fixtures __fixtures__ fixture cypress playwright testing "
    "__snapshots__ test-utils integration-tests __testfixtures__ type-tests "
    "example examples demo demos playground playgrounds sandbox samples sample benchmark benchmarks bench storybook .storybook "
    ".codesandbox integration "
    "docs doc documentation website www dev-docs site docs_app apps-docs issue_template".split())
ASIDE_ENDS = (".test", "-test", "-tests", "-e2e")
SIGN = re.compile(r"\s*([{}:,]?)\s*")  # lo que separa las partes de un JSON
# Lo que un package.json cuenta del proyecto y no usa para conectarse
ABOUT = set("author contributors maintainers homepage repository bugs funding license licenses description keywords "
            "sponsor collective people".split())


class Place(NamedTuple):
    name: str  # como se escribe en el DNS: en minúsculas, y con «xn--» si tiene otras letras
    line: int
    # Falso en comentarios, pruebas, ejemplos y documentación, donde es normal nombrar un sitio cualquiera, y cuando el nombre
    # es solo uno de los posibles. Se compara igual con las listas de malware, pero no se pregunta su fecha
    counts: bool


class TooMuchWork(Exception):
    """Leer el archivo es demasiado trabajo, como si estuviera hecho para eso, y no se revisó entero. Quien lo lee tiene que
    decirlo: es «Revisa antes», nunca limpio."""


# ---------- las listas ----------
@lru_cache(maxsize=None)
def _listed_in(overlay: Optional[str], name: str) -> FrozenSet[str]:
    """Las líneas de una de las listas, leída del overlay si está ahí. Se lee cuando hace falta: npm-guard arranca con
    cada instalación."""
    raw = lists_store.read(name, DATA, overlay)
    return frozenset(line for line in raw.decode("utf-8").split("\n") if line and not line.startswith("#"))


def _listed(name: str) -> FrozenSet[str]:
    """Las líneas de la lista que vale en esta Mac."""
    return _listed_in(OVERLAY, name)


def known_names() -> FrozenSet[str]:
    """Los dominios de malware de npm que trae la herramienta. Los de src/lib/indicators.zsh van aparte."""
    return _listed("known.txt")


@lru_cache(maxsize=None)
def _rdap_in(overlay: Optional[str]) -> Dict[str, str]:
    return dict(line.split() for line in _listed_in(overlay, "rdap.txt"))


def _rdap() -> Dict[str, str]:
    return _rdap_in(OVERLAY)


def rdap_server(name: str) -> Optional[str]:
    """La dirección, que termina en «/», donde se pregunta la fecha de un dominio. None si su registro no la da por https."""
    return _rdap().get(name.rpartition(".")[2])


def _suffix(name: str, rules: FrozenSet[str]) -> int:
    """Cuántas partes del final son un sufijo, como «co.uk», bajo el que cualquiera registra un nombre. 0 si no hay."""
    labels = name.split(".")
    for size in range(min(len(labels), MAX_SUFFIX), 0, -1):
        end = ".".join(labels[-size:])
        if f"!{end}" in rules:  # la excepción de un comodín
            return size - 1
        if end in rules or f"*.{end.partition('.')[2]}" in rules:
            return size
    return 0


def is_shared(name: str) -> bool:
    """Si es de un alojamiento que usa cualquiera, como vercel.app: su fecha no dice nada de quien lo usa."""
    return _suffix(name, _listed("shared_hosting.txt")) > _suffix(name, _listed("suffixes.txt"))


def _owned(name: str, size: int) -> Optional[str]:
    """El sufijo de ese tamaño y la parte de quien lo registró. None si no hay tal parte o es un nombre reservado."""
    labels = name.split(".")
    owned = ".".join(labels[-size - 1:])
    good = size and len(labels) > size and "_" not in owned and not RESERVED & {owned, labels[-1]} and NAME.fullmatch(name)
    return owned if good else None


def registrable(name: str) -> Optional[str]:
    """El dominio principal, o el nombre que da un alojamiento compartido. None si es un sufijo, una IP o uno reservado."""
    return _owned(name, max(_suffix(name, _listed("suffixes.txt")), _suffix(name, _listed("shared_hosting.txt"))))


def kind_of(name: str, known: Container[str]) -> Optional[str]:
    """"known" si está en `known`, "pass_through" si es un servicio de paso, o None. Un nombre cubre sus subdominios."""
    labels = name.split(".")
    covers = [".".join(labels[start:]) for start in range(len(labels))]
    if any(one in known for one in covers):
        return "known"
    return "pass_through" if any(one in _listed("pass_through.txt") for one in covers) else None


# ---------- el nombre de una dirección ----------
def _letter(found: "re.Match[str]") -> str:
    letter = chr(int(found[found.lastindex or 0], 16))
    return found[1] + ("\\n" if letter < " " else "\\" + letter if letter in CLOSED or letter == "\\" else letter)


def _plain(text: str) -> str:
    """El texto con «\n» al final de cada línea, y con cada letra que estaba escrita con su número como es."""
    for end in ("\r\n", "\r", "\u2028", "\u2029"):  # con todos ellos termina un comentario de JavaScript
        text = text.replace(end, "\n")
    # Las que no caben en cuatro cifras se escriben con dos números, y así vuelven a ser una sola letra
    return ESCAPED.sub(_letter, text).encode("utf-16-le", "surrogatepass").decode("utf-16-le", "surrogatepass")


def _punycode(label: str) -> str:
    """Una parte de un nombre como se escribe en el DNS (RFC 3492). La función de Python da lo mismo, y con letras elegidas para
    eso tarda seis veces más."""
    placed = [index for index, one in enumerate(label) if one.isascii()]
    out = "".join(label[index] for index in placed) + "-" * bool(placed)
    last, spot, bias, slow = 128, 0, 72, 700
    for letter, index in sorted((ord(one), index) for index, one in enumerate(label) if not one.isascii()):
        here = bisect(placed, index)
        rest = extra = (letter - last) * (len(placed) + 1) + here - spot
        last, spot = letter, here + 1
        placed.insert(here, index)
        for base in range(36 - bias, 1000, 36):
            edge = min(max(base, 1), 26)
            if rest < edge:
                break
            rest, digit = divmod(rest - edge, 36 - edge)
            out += DIGITS[edge + digit]
        out += DIGITS[rest]
        extra //= slow
        extra += extra // len(placed)
        bias, slow = 0, 2
        while extra > 455:
            extra //= 35
            bias += 36
        bias += 36 * extra // (extra + 38)
    return "xn--" + out


def _tail(text: str) -> Optional[str]:
    return _tail_in(text, OVERLAY)


@lru_cache(maxsize=1024)
def _tail_in(text: str, overlay: Optional[str]) -> Optional[str]:
    """El dominio con el que termina un texto. Lo que va antes de la parte que alguien registró puede tener cualquier letra, y
    del nombre queda desde la última que no va en el DNS."""
    if not text.isascii():
        # Como los navegadores y Node. `encode("idna")` cambia la «ß» por «ss», que es otro dominio
        text = unicodedata.normalize("NFKC", text).replace("。", ".")
    labels: List[str] = []
    for label in reversed(text.lower().rstrip("._-").split(".")):
        if not label.isascii():
            label = _punycode(label) if len(label) < MAX_LABEL - 4 and label.isprintable() else ""
        if not LABEL.fullmatch(label):
            break
        labels.insert(0, label)
    name = ".".join(labels)
    return name if _owned(name, _suffix(name, _listed_in(overlay, "suffixes.txt"))) else None


def _domains(text: str) -> List[str]:
    """Los dominios que nombra un pedazo de dirección. Son dos si una coma puede ser del nombre o de una lista."""
    text = UNSEEN.sub("", text.partition(":")[0])
    letters = LETTERS.match(text)
    first = letters[0][:MAX_NAME] if letters else ""
    names = [name for name in map(_tail, dict.fromkeys((text[-MAX_NAME:], first))) if name]
    if not names:  # las otras letras eran del texto que sigue: «https://x.com的文档»
        names = [name for name in (_tail(re.sub(r"[^\x00-\x7f].*", "", first, flags=re.S)),) if name]
    return list(dict.fromkeys(names))


class _Work:
    """Las letras que todavía se pueden leer de un archivo. Varias direcciones pueden tener adentro el mismo pedazo, y cada una
    lo lee otra vez. Se cuentan letras y no segundos para que un archivo dé lo mismo en todas las computadoras."""

    def __init__(self, text: str) -> None:
        self.left = MAX_WORK * (len(text) + 1000)

    def spend(self, letters: int) -> bool:
        self.left -= letters
        return self.left >= 0


def _in_server(server: str, is_key: bool, work: _Work) -> Iterator[Tuple[str, bool]]:
    """Los dominios de lo que va entre la «@» y el camino, y si el texto dice que es ese. Cada «*» es una variable."""
    if "%" in server:
        server = _decoded(server)
    is_open, server = True, SERVER_END.split(server, 1)[0]
    for found in PIECE.finditer(server):
        piece = found[1]
        if not work.spend(NAME_COST + len(piece) * (1 if piece.isascii() else OTHER_COST)):
            return
        names = _domains(piece)
        goes_on = found.end() < len(server) and piece.endswith((".", "-", "_")) and bool(LETTERS.fullmatch(piece))
        for name in names:
            # `${carpeta}install.sh`
            is_file = is_key and found.start(1) > 0 and piece.lower().startswith(registrable(name) or name)
            yield name, is_open and not goes_on and not is_file
        is_open = is_open and (goes_on or not names)


def _decoded(text: str) -> str:
    """Las letras escritas como «%61», también si «%» está escrito así. La función de Python llena la memoria con 2 MB."""
    raw = CODED.sub(lambda found: bytes([int(found[1], 16)]), NESTED.sub("%", text).encode("utf-8", "surrogatepass"))
    return VARIABLE.sub("*", raw.decode("utf-8", "replace"))


def _in_address(text: str, quote: str, is_key: bool, is_encoded: bool, has_path: bool, work: _Work) -> Dict[str, bool]:
    """Los dominios a los que puede llegar lo que sigue a «https://», y si el texto dice que es ese. Con `quote`, el texto
    termina en esa comilla; sin ella no se sabe dónde, y lo que sigue a un espacio solo puede ser de la dirección."""
    text = VARIABLE.sub("*", text)
    near = (text.partition("\\") if quote else END.split(text, 1))[0]
    far = text[len(near):]
    if is_encoded:
        near, far = _decoded(near), _decoded(far)
    user, _, server = near.rpartition("@")  # antes de la última «@» van el usuario y la clave
    is_doubt = far[:2] in ("\\@", "\\.")  # la barra desaparece en JavaScript, y en otros lenguajes se queda
    if is_key and (far and not is_doubt or not VALUE.fullmatch(server)):  # el valor tiene que ser solo la dirección
        return {}
    is_mail = is_key and bool(user) and (user.lower().startswith("mailto:") or not (has_path or ":" in near))
    found: Dict[str, bool] = {}
    for name, is_sure in _in_server(server, is_key, work):
        found[name] = found.get(name, False) or is_sure and not is_mail
    is_only = bool(quote) and not found and not is_doubt
    for name, is_sure in _in_server(user, False, work):
        found.setdefault(name, False)
        if is_sure:  # si algo corta el texto antes de la «@», el servidor es el primero
            break
    whole = REMOVED.sub("", near + far) if quote else far if "@" in far else ""
    for name, is_sure in _in_server(whole.rpartition("@")[2], False, work) if whole != near else ():
        found.setdefault(name, is_sure and is_only)
    return found


@lru_cache(maxsize=None)
def _stop(is_encoded: bool, more: str = "") -> "re.Pattern[str]":
    encoded = "|&|%(?:25){0,20}(?:2f|3f|23|5c)" if is_encoded else ""
    return re.compile(rf"[/?#\n]|\\(?![nrt\"'`@.]){encoded}{more}", re.I)


def _end(text: str, start: int, quote: str, is_encoded: bool, work: _Work) -> int:
    """Dónde empieza el camino de una dirección, o termina el texto en el que está. La barra de «${a / b}» no cuenta. -1 si
    `quote` no se cierra."""
    stop = _stop(is_encoded, rf"|(?P<braces>{BRACES})|" + (rf"(?<!\\){quote}" if quote else r"[\s\"'`<>]"))
    found = stop.search(text, start)
    while found and found["braces"]:
        found = stop.search(text, found.end())
    if found and not quote:  # la dirección ya terminó: las llaves que siguen no son sus variables
        found = _stop(is_encoded).search(text, found.start())
    end = found.start() if found else len(text)
    rest = CLOSED[quote].match(text, end) if quote else None
    work.spend((rest.end() if rest else end) - start)
    return end if not rest or rest[1] else -1


def _names_in(text: str) -> Iterator[Tuple[int, str, bool]]:
    """En qué lugar del texto empieza cada dirección, cada dominio al que puede llegar, y si el texto dice que es ese."""
    work = _Work(text)
    for found in START.finditer(text):
        quote, start = found["key"] or text[found.start() - 1:found.start()], found.end()
        is_encoded = bool(found["encoded"])
        end = _end(text, start, quote, is_encoded, work) if quote in CLOSED else -1
        if end < 0 and not found["key"]:
            quote, end = "", _end(text, start, "", is_encoded, work)
        if end >= 0:
            has_path = text.startswith("/", end)
            names = _in_address(text[start:end], quote, bool(found["key"]), is_encoded, has_path, work)
            for name, is_sure in names.items():
                yield found.start(), name, is_sure
        if work.left < 0:
            raise TooMuchWork


# ---------- si cuenta ----------
def is_aside(path: str) -> bool:
    """Si es una prueba, un ejemplo, documentación, o un archivo que escribió un programa."""
    *folders, name = path.lower().split("/")
    kind = name.rpartition(".")[2]
    return (
        kind in DOCUMENTS or kind == "lock" or name in LOCKS or name == ".all-contributorsrc" or name.endswith(GENERATED)
        or "." not in name and bool(DOCUMENT.match(name)) or bool(TEST.search(name))
        or any(folder in ASIDE or folder.endswith(ASIDE_ENDS) for folder in folders)
    )


def _about(text: str, path: str) -> List[Tuple[int, int]]:
    """Dónde empieza y termina cada parte de un package.json que solo habla del proyecto, la última primero. Ninguna si no se
    entiende."""
    if path.lower().rpartition("/")[2] != "package.json":
        return []
    text = text.replace("\\'", '\\"').replace("\\`", '\\"')  # así quedó una comilla escrita con su número, y en JSON no vale
    read = json.JSONDecoder(parse_int=str, parse_float=str, strict=False).raw_decode
    parts, sign, wanted = [], SIGN.match(text), "{"
    try:
        while sign and sign[1] == wanted:
            key, end = read(text, sign.end())
            colon = SIGN.match(text, end)
            _, end = read(text, colon.end() if colon and colon[1] == ":" else len(text))
            if key.lower() in ABOUT:
                parts.append((sign.end(), end))
            sign, wanted = SIGN.match(text, end), ","
    except (ValueError, AttributeError, RecursionError):
        return []
    return parts[::-1] if sign and sign[1] == "}" and sign.end() == len(text) else []


class _Lines:
    """En qué línea está cada dirección, y si la línea es un comentario. Se pregunta en orden y nada se lee dos veces: en un
    archivo de una sola línea, buscar siempre desde el principio tardaría horas."""

    def __init__(self, text: str, path: str) -> None:
        self.text = text
        kind = path.lower().rpartition(".")[2]
        self.marks = MARKS - ({"//", "/*"} if kind in NOT_SLASH else {"#"} if kind in NOT_HASH else set())
        self.number, self.seen = 1, 0
        self._start(0)

    def _start(self, place: int) -> None:
        found = COMMENT.match(self.text, place)
        found = found if found and found[1] in self.marks else None
        self.is_comment = bool(found)
        self.close = CLOSES.get(found[1]) if found else None
        self.seen = place if not found else found.start(1) if found[1] == "*" else found.end(1)

    def at(self, place: int) -> Tuple[int, bool]:
        passed = self.text.count("\n", self.seen, place)
        if passed:
            self.number += passed
            self._start(self.text.rindex("\n", self.seen, place) + 1)
        if self.close and self.text.find(self.close, self.seen, place) >= 0:  # el comentario terminó y sigue el código
            self.is_comment, self.close = False, None
        self.seen = max(self.seen, place)
        return self.number, self.is_comment


def addresses_in(text: str, path: str) -> Iterator[Place]:
    """Los dominios a los que se conecta el texto de un archivo, en orden y con los repetidos. De un archivo que corre solo,
    `counts` no importa: hay que tomarlo entero, se llame como se llame. Puede terminar con `TooMuchWork`: lo que encontró
    hasta ahí ya salió, y del resto del archivo no se sabe nada."""
    text = _plain(text)
    lines, aside, about = _Lines(text, path), is_aside(path), _about(text, path)
    for place, name, is_sure in _names_in(text):
        number, is_comment = lines.at(place)
        while about and about[-1][1] <= place:
            about.pop()
        yield Place(name, number, is_sure and not (aside or is_comment or about and about[-1][0] <= place))
