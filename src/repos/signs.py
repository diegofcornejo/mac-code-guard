"""Lo que tiene de sospechoso el código de un archivo: ejecuta lo que descarga, está escondido u ofuscado.

El texto lo pudo escribir un atacante. Nada se corre: solo se busca, y ninguna búsqueda puede tardar minutos. Por eso cada
repetición tiene un máximo y cada patrón recorre el texto una vez. No es un lector de cada lenguaje: quien quiera esconder
algo de una lectura siempre puede, y para eso está la instalación vigilada.
"""
import os
import re
import sys
from bisect import bisect_right
from itertools import islice
from typing import Container, Dict, Iterator, List, NamedTuple, Optional, Tuple

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "lib")]

from commands import DECODES, commands_in  # noqa: E402
from flow import Has  # noqa: E402
from domains import DOCUMENTS, NOT_SLASH, TooMuchWork  # noqa: E402
from others import MAY_HAVE_ONE  # noqa: E402
from pieces import Pieces  # noqa: E402
from programs import CLOSING, DOWNLOADS, MAY_RUN, RUNS, Asked, asked_by, danger_in, doubts_in, in_script  # noqa: E402
from programs import BRINGS, runs_download  # noqa: E402
from redact import redact  # noqa: E402
from texts import STRING  # noqa: E402

MAX_FRAGMENT = 160
LOOK = 1000  # letras de la línea que se limpian para sacar un fragmento
NEAR_START = 60  # letras: si la línea empieza más atrás, el fragmento empieza en el lugar


class Sign(NamedTuple):
    code: str
    line: int
    snippet: str
    name: str = ""


def fragment(text: str, place: int) -> str:
    """Lo que hay en ese lugar, en una línea corta y sin credenciales. Desde el comienzo de la línea, si está cerca."""
    before = text[max(0, place - NEAR_START):place]
    start = place - len(before.rpartition("\n")[2]) if "\n" in before or place < NEAR_START else place
    end = text.find("\n", start, start + LOOK)
    is_cut = end < 0 and len(text) > start + LOOK
    return redact(text[start:end if end >= 0 else start + LOOK].strip(), cut=is_cut)[:MAX_FRAGMENT]


def sign(code: str, text: str, place: int, name: str = "") -> Sign:
    return Sign(code, text.count("\n", 0, place) + 1, fragment(text, place), name)


# ---------- los comentarios ----------
# Solo donde es claro que empieza uno: «https://a» no lo es, y tomar código por un comentario sería no mirarlo
SLASH = re.compile(r"\\.|[\"'`\n]|(?<![^\s;,(){}])(?://|/\*)|/(?![/*])", re.S)
# Una expresión regular de JavaScript puede tener una comilla: /[`"]/. Después de un nombre o de un «)», «/» es dividir
BEFORE_PATTERN = re.compile(
    r"(?:[(,=:\[&|?{};*%~^]|=>|(?<![\w$)\]])!|(?<!\+)\+|(?<!-)-"
    r"|(?<![\w$.])(?:return|typeof|case|do|else|in|of|void|delete|throw|yield|await))\Z")
IN_PATTERN = re.compile(r"\\[^\n]|[/\[\]\n]")
SPACES = 50  # letras antes de una que se miran
SHELL_KINDS = {"sh", "bash", "zsh", "ksh", "fish", "command", "envrc", "ps1", "bat", "cmd"}
SHEBANG = re.compile(r"#![^\n]{0,99}\b(?:ba|z|da|k|fi)?sh\b")
HASH_SHEBANG = re.compile(SHEBANG.pattern + r"|#![^\n]{0,99}\b(?:python|ruby|perl)")
HASH = re.compile(r"\\.|\"\"\"|'''|[\"'`\n]|(?<!\S)#", re.S)
# Con qué se escribe cada lenguaje. El primero es el nombre que se le pone a un archivo que no lo dice
KINDS = {"sh": ("sh", *sorted(SHELL_KINDS - {"sh"})), "js": ("js", "cjs", "mjs", "ts", "cts", "mts", "jsx", "tsx"),
         "py": ("py", "pyi", "pyw"), "rb": ("rb",), "php": ("php",)}
KIND_OF = {"sh": "sh", "python": "py", "pypy": "py", "ruby": "rb", "perl": "rb", "php": "php",
           **dict.fromkeys(("node", "nodejs", "bun", "deno", "tsx", "ts-node"), "js")}
UNDERSTOOD = {*KINDS["js"], *KINDS["py"], *KINDS["rb"], *KINDS["php"], "pl", "vue", "svelte", "astro", "html", "htm"}
SAYS_LANGUAGE = re.compile(r"#![^\n]{0,99}\b(?:(?P<py>python|pypy)|node|bun|deno|tsx)")
IN_LINE = re.compile(r"[^\n]+")
MAX_PARTS = 10_000  # cada una ocupa mucho más que sus letras


def suffix_of(path: str) -> str:
    return path.lower().rpartition("/")[2].rpartition(".")[2]


# Solo donde de verdad hay pruebas. En demo/ o en www/ también puede estar el programa
TEST = re.compile(r"(?:.*/)?(?:tests?|__tests__|fixtures)/.*|.*\.(?:test|spec)\.\w{1,9}", re.S | re.I)


IS_JSON = re.compile(r"\s{0,99}\{\s{0,99}\"\w{1,40}\"\s{0,99}:")  # ningún programa de JavaScript puede empezar así


def kind_of(path: str, language: str) -> str:
    """Con qué nombre hay que leer lo que se corre con ese lenguaje. Vacío si no se sabe, o si el suyo ya lo dice."""
    kind = KIND_OF.get(language, "")
    return "" if not kind or suffix_of(path) in KINDS[kind] else kind


def as_kind(path: str, kind: str) -> str:
    """Un archivo, con un nombre que dice qué es. «_» para que «a.test» no parezca una prueba."""
    return f"{path}_.{kind}" if kind else path


def is_script(text: str, path: str, runs_alone: bool) -> bool:
    """Si es un script de la Terminal. Lo que corre solo puede no decirlo en ningún lado: «sh ./instalar»."""
    name = path.rpartition("/")[2]
    return suffix_of(path) in SHELL_KINDS or bool(SHEBANG.match(text)) or (
        runs_alone and "." not in name and not text.startswith("#!"))


def uses_hash(text: str, path: str) -> bool:
    """Si sus comentarios empiezan con «#», y no con «//»."""
    return suffix_of(path) in NOT_SLASH | SHELL_KINDS or bool(HASH_SHEBANG.match(text))


def _language_of(text: str, path: str, runs_alone: bool) -> Optional[str]:
    """El lenguaje, si es uno en el que se sabe qué recibe cada nombre. Vacío si es otro: ahí solo se cree lo que está escrito.
    None si no se busca. En Rust, «spawn(» empieza un hilo, y no un programa."""
    suffix = suffix_of(path)
    says = SAYS_LANGUAGE.match(text)
    if suffix in KINDS["py"] or says and says["py"]:
        return "py"
    if suffix in KINDS["js"] or says and suffix not in UNDERSTOOD:
        return "ts" if suffix in ("ts", "mts", "cts") else "js"
    return "" if runs_alone or suffix in UNDERSTOOD or "." not in path.rpartition("/")[2] or text[:2] == "#!" else None


def _is_pattern(text: str, start: int) -> bool:
    """Si la «/» que está ahí puede empezar una expresión regular."""
    before = text[max(0, start - SPACES):start].rstrip()
    return bool(BEFORE_PATTERN.search(before[-9:])) if before else start < SPACES


def _end_of_pattern(text: str, start: int) -> Tuple[int, bool]:
    """Dónde termina, y si de verdad era una: tiene que cerrar en su línea. En «[/]», la barra es una letra más."""
    in_class = False
    for found in IN_PATTERN.finditer(text, start + 1):
        if found[0] == "\n" or found[0] == "/" and not in_class:
            return found.end(), found[0] == "/"
        in_class = found[0] == "[" or in_class and found[0] != "]"
    return len(text), False


def without_comments(text: str, is_hash: bool, with_strings: bool = True) -> str:
    """El mismo texto, con espacios donde había un comentario. Así cada letra sigue en su lugar. Sin `with_strings`, los textos
    entre comillas quedan como «_»."""
    done: List[str] = []
    parts: List[str] = []
    copied = passed = opened = unclosed = 0
    quote, can_close = "", True

    def blank(start: int, end: int, letter: str = " ") -> None:
        nonlocal copied
        parts.extend((text[copied:start], IN_LINE.sub(lambda line: letter * len(line[0]), text[start:end])))
        copied = end
        if len(parts) > MAX_PARTS:
            done.append("".join(parts))
            parts.clear()

    for found in (HASH if is_hash else SLASH).finditer(text):
        mark, start = found[0], found.start()
        if start < passed or mark[0] == "\\":
            continue
        if quote:
            if mark == quote and not with_strings and quote != "`":
                blank(opened, start, "_")
            if mark == quote or mark == "\n" and quote in ("'", '"'):  # no se cerró en su línea: no era un texto
                quote = ""
        elif mark[0] in "\"'`":
            quote, opened = mark, found.end()
        elif mark == "/*":
            end = text.find("*/", start + 2) if can_close else -1
            can_close = end >= 0  # si nada lo cierra no es un comentario, y no se vuelve a buscar
            if can_close:
                passed = end + 2
                blank(start, passed)
        elif mark == "/":
            if start >= unclosed and _is_pattern(text, start):
                end, is_closed = _end_of_pattern(text, start)
                passed, unclosed = (end, unclosed) if is_closed else (passed, end)  # en esa línea no se vuelve a buscar
        elif mark != "\n":
            end = text.find("\n", start)
            passed = len(text) if end < 0 else end
            blank(start, passed)
    return "".join([*done, *parts, text[copied:]])


# ---------- código escondido u ofuscado ----------
MANY_SPACES = re.compile(r"(?<![^\S\n])[^\S\n]{150,}(?=\S)")
CODE = re.compile(r"[\w$)\]][\"'`]?\s{0,3}(?:\(|=[^=]|;)|[;|&]\s{0,3}\w")
DECODERS = (r"atob|Buffer\s{0,9}\.\s{0,9}from|unescape|decodeURIComponent|String\s{0,9}\.\s{0,9}fromCharCode"
            r"|(?:base64\s{0,9}\.\s{0,9})?b64decode|base64_decode|gzinflate|zlib\s{0,9}\.|marshal\s{0,9}\.|codecs\s{0,9}\.")
OBFUSCATED = tuple(re.compile(pattern) for pattern in (
    r"(?:\\x[2-7][0-9a-fA-F]){30}|(?:\\u00[2-7][0-9a-fA-F]){30}",  # nadie escribe así una letra que se puede escribir
    r"\beval\s{0,9}\(\s{0,9}function\s{0,9}\(\s{0,9}p\s{0,9},\s{0,9}a\s{0,9},\s{0,9}c\s{0,9},\s{0,9}k\b",
    rf"(?<![\w$.])(?:eval|Function|exec){CLOSING}[\s\"'(]{{0,9}}(?:{DECODERS})",
    r"\bfromCharCode\((?:\s{0,9}\d{1,3}\s{0,9},){30}",
    r"(?<![\[\]()!+])[\[\]()!+]{300}",
))
NAMED_BY_A_PROGRAM = ((re.compile(r"\b_0x[0-9a-fA-F]{4,8}\b"), 10), (re.compile(r"(?<![\w$])_\$_[0-9a-f]{4}\b"), 3))
RESULTS = {"dist", "build"}


COMMENT_END = re.compile(r"\*{1,2}/")
MAX_COMMENTS = 20  # seguidos, cada uno junto al final del otro
NEAR_LINES = 2000  # letras antes de un comentario donde se busca el código que tiene arriba
OPENING = re.compile(  # de una función, y nada más en esa línea
    r"(?:\*{1,2}/ ?)?(?:async )?function [\w$]{1,100} ?\((?:[\w$]{1,100}(?:, ?[\w$]{1,100}){0,20})?\) ?\{[ \t]*(?:\n|\Z)")


MAX_LINE = 300  # letras de una línea que no se ve
MAX_TEXT = 5  # y de un texto que tenga, con sus comillas. Uno más largo puede ser una orden o una dirección
# Lo que puede llamar una línea así sin que importe qué recibe. Todo lo demás no se sabe qué hace, y «replace» también llama a
# la función que le dan
HARMLESS = re.compile(
    r"(?:(?<![\w$.])(?:function(?:\s{1,9}[\w$]{1,100})?|if|for|while|switch|return|typeof|in|of)"
    r"|\.\s{0,9}(?:slice|split|join|trim|substring|substr|indexOf|lastIndexOf|includes|startsWith|endsWith|concat|push|charAt"
    r"|toString|toLowerCase|toUpperCase|hasOwnProperty|test|match|keys"
    r"|replace(?=\s{0,9}\([^()]{1,200},\s{0,9}(?:'[^'\n]{0,99}'|\"[^\"\n]{0,99}\")\s{0,9}\))))\s{0,9}\(")
DOES = re.compile(  # llama a otra cosa, carga algo, o toca lo que tiene la computadora o la página
    r"[\w$\])}\"'?.]\s*\(|`|\\[ux]|/[/*]|<[a-zA-Z]"
    r"|(?<![\w$])(?:new|import|export|require|module|process|global|globalThis|window|self|document|location|src|href"
    r"|innerHTML|with)(?![\w$])")


def _is_harmless(code: str, place: int) -> bool:
    """Si lo que sigue en esa línea se sabe entero, y no descarga, ejecuta ni carga nada."""
    end = code.find("\n", place, place + MAX_LINE)
    if end < 0 and len(code) > place + MAX_LINE:
        return False
    line = code[place:end if end >= 0 else len(code)]
    return not any(one.search(line) for one in (MAY_RUN, BRINGS, DECODES, DOWNLOADS)) and not DOES.search(
        HARMLESS.sub(";(", line)) and all(len(one[0]) <= MAX_TEXT for one in STRING.finditer(line))


def _reaches(line: str, column: int) -> bool:
    """Si esa línea llega hasta esa columna. Solo cuentan las letras que seguro ocupan un lugar: hay unas que no se ven."""
    return sum(" " <= one <= "~" for one in line) >= column - 3


def _is_full(line: str, column: int) -> bool:
    """Lo mismo, si además no son casi todos espacios."""
    return _reaches(line, column) and sum("!" <= one <= "~" for one in line) * 2 >= column


def _end_of_comment(text: str, code: str, place: int) -> str:
    """Si ahí termina un comentario, y lo que sigue está en una columna a la que ya llegaba el código que se ve: "beside" si
    empezó junto a ese código, y "below" si empezó en la línea de abajo. Babel deja así los que estaban entre dos líneas."""
    is_beside = True
    for _ in range(MAX_COMMENTS):
        end = COMMENT_END.match(text, place)
        start = text.rfind("/*", 0, place) if end and not code[place].strip() else -1
        if start < 0 or code[start:place + 2].strip():
            return ""
        line, first = text.rfind("\n", 0, start) + 1, text.rfind("\n", 0, place) + 1
        column = place - first
        if text.count(" ", first, place) < column:  # una tabulación ocupa mucho más que una letra
            return ""
        is_beside = is_beside and _reaches(text[line:start], column)
        gap = MANY_SPACES.search(text, line, start + 1)
        if gap:
            place = gap.end()
            continue
        if text[line:start].strip():
            return "beside" if is_beside and _is_full(text[line:start], column) and code[line:start].strip() else ""
        above = code[max(0, line - NEAR_LINES):line].rstrip()
        return "below" if _is_full(above[above.rfind("\n") + 1:], column) else ""
    return ""


def not_a_comment(text: str, code: str, language: str) -> Optional[int]:
    """Dónde se ejecuta algo que se quitó porque parecía un comentario, si puede no serlo: en `${` /*`}`, «/*» es parte de un
    texto. `code` es el texto sin comentarios."""
    gone = [found.start() for found in RUNS.finditer(text) if code[found.end() - 1] == " "] if MAY_RUN.search(text) else []
    if not gone or not BRINGS.search(text):
        return None
    pieces = Pieces(text, language)
    if pieces.is_odd:
        return gone[0]
    starts, ends = pieces.starts, pieces.ends
    return next((place for place in gone if ends[max(0, bisect_right(starts, place) - 1)] > place >= starts[0]), None)


def many_spaces(text: str, code: str) -> Iterator[Tuple[int, int, bool]]:
    """Dónde hay 150 espacios, dónde sigue algo, y si parece código: una tabla también los tiene. `code` es el texto sin
    comentarios."""
    for found in MANY_SPACES.finditer(text):
        end = text.find("\n", found.end(), found.end() + 300)
        yield found.start(), found.end(), bool(CODE.search(code, found.end(), end if end >= 0 else found.end() + 300))


def obfuscated(text: str) -> Optional[int]:
    for pattern in OBFUSCATED:
        found = pattern.search(text)
        if found:
            return found.start()
    for pattern, times in NAMED_BY_A_PROGRAM:
        names = list(islice(pattern.finditer(text), times))
        if len(names) == times:
            return names[0].start()
    return None


# ---------- un archivo ----------
def signs_in(text: str, path: str, runs_alone: bool, is_shell: bool, environment: Container[str],
             asked: Optional[Asked] = None, has: Optional[Has] = None) -> Iterator[Sign]:
    """Lo que hay en el código de un archivo, una vez cada cosa. `runs_alone` si lo corre algo sin que la persona lo pida: ahí
    no importa cómo se llama ni en qué carpeta está. `is_shell` si lo corre una Terminal. En `asked` quedan los archivos que
    corre él, y `has` dice si el repositorio tiene uno. Puede terminar con `TooMuchWork`, como `addresses_in`."""
    asked = {} if asked is None else asked
    if not runs_alone and (suffix_of(path) in DOCUMENTS or suffix_of(path) == "map" and IS_JSON.match(text)):
        return
    is_hash = is_script(text, path, runs_alone) or uses_hash(text, path)  # por lo que es, y no por quién lo corre
    is_js = suffix_of(path) in KINDS["js"]
    may_run = bool(MAY_RUN.search(text) or MAY_HAVE_ONE.search(text) and BRINGS.search(text))
    commands = commands_in(text, path, has) if is_shell else None
    asked.update(asked_by(commands) if commands else ())
    is_looked = may_run or MANY_SPACES.search(text) or commands and commands.doubts
    code = without_comments(text, is_hash) if is_looked else text
    # En una prueba, lo que va entre comillas es un ejemplo si nada lo ejecuta. El resto se mira igual que en cualquier parte
    bare = without_comments(text, is_hash, False) if is_looked and not runs_alone and TEST.fullmatch(path) else ""
    spaced = None
    for place, end, is_code in many_spaces(text, code):
        if not runs_alone and (not is_code or bare and bare[place] == "_"):
            continue
        ended = "" if is_hash else _end_of_comment(text, code, end)
        if ended == "beside":
            continue
        is_seen = OPENING.match(text, end) or is_js and ended == "below" and _is_harmless(code, end)
        if runs_alone or is_hash or not is_seen:
            yield sign("hidden_code", text, place)
            break
        spaced = place if spaced is None else spaced
    else:
        if spaced is not None:
            yield sign("spaced_code", text, spaced)
    found = obfuscated(text) if runs_alone or not RESULTS & set(path.lower().split("/")[:-1]) else None
    if found is not None:
        yield sign("obfuscated", text, found)
    places: Dict[str, int] = {}
    is_whole = True
    if commands and runs_alone:
        place = danger_in(commands)
        places = doubts_in(commands) if place is None else {"autorun_malicious": place}
    elif commands:
        places = in_script(commands, bare, environment)
    yield from (sign(name, text, place) for name, place in places.items())
    if may_run and not places.keys() & {"autorun_malicious", "runs_download"}:
        language = _language_of(text, path, runs_alone)
        run = runs_download(code, is_hash, environment, runs_alone, bare, asked, language=language)
        place = None if run.code or not language else not_a_comment(text, code, language)
        if run.code and run.code not in places:
            yield sign(run.code, text, run.place)
        elif place is not None and "may_run_download" not in places:
            yield sign("may_run_download", text, place)
        is_whole = run.is_whole
    if not is_whole or commands and not commands.is_whole:
        raise TooMuchWork
