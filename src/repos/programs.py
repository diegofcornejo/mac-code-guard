"""Si un programa ejecuta un texto que descargó.

Se siguen los nombres por los que pasa, también de una función a otra. No es un lector de cada lenguaje: siempre hay otra forma
de escribirlo. Por eso, si un archivo descarga algo y ejecuta un texto que no está escrito ahí, y no se ve cómo se llega de uno
al otro, eso también se dice.
"""
import os
import re
import sys
from array import array
from bisect import bisect
from itertools import islice
from operator import add
from typing import Callable, Container, Dict, FrozenSet, Iterator, List, NamedTuple, Optional, Pattern, Set, Tuple

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE]

from commands import GETS, OBJECT, Commands  # noqa: E402
from domains import TooMuchWork  # noqa: E402
from flow import IN_SIGHT, MAX_PATH, NOTE, VARIABLE, Ran, Written  # noqa: E402
from given import JS_WORDS, PY_WORDS, TooMany  # noqa: E402
from others import MAY_HAVE_ONE, first_other, imported_in, options_of_node, timer  # noqa: E402
from orders import ANY_FILE, SHORT, THE_FILE, Orders, as_variable  # noqa: E402
from runners import runners_in  # noqa: E402
from shell import Source, Work  # noqa: E402
from texts import MODULES, QUOTED, RENAMED, STRING, Texts, literal_at, names_of, tagged  # noqa: E402

# Al llegar a cualquiera de estos, el archivo no se terminó de mirar, y se dice
MAX_USES = 500  # descargas, lugares donde se guarda algo o se ejecuta un texto. Un archivo normal no llega a 100
MAX_ARGUMENT = 1_000_000  # letras de lo que recibe una función
MAX_ARGUMENTS = 5_000_000  # y todas las de un archivo
MAX_WASTED = 50_000_000  # letras que se miran sin encontrar dónde termina. Es más rápido, y no dice nada del archivo
MAX_COMMENT = 2000  # de uno pegado al código: eval/* … */(a)
RUNNER = re.compile(
    r"(?:eval|Function|constructor|_compile|Worker|system|popen|(?:exec|spawn|runIn)\w{0,20})[\"'`\])\s]{0,9}\Z")
MAX_ROUNDS = 10  # veces que se recorre lo que rodea a una descarga: una función puede estar escrita antes de lo que recibe

ROOT = re.compile(r"(?<![\w$.])(?:[^\W\d]|\$)[\w$]*")  # de «a.b.c», el primero
TYPE = r"(?:[ \t]{0,9}:[ \t]{0,9}[\w<>\[\]|.]{1,60})?"
INNER = r"[^()]{0,300}(?:\([^()]{0,300}\)[^()]{0,100}){0,3}"  # lo que hay entre los paréntesis de una llamada
GIVEN = re.compile(  # los nombres con los que una función recibe la respuesta
    r"([\w$]{1,40}|\{[^{}()]{1,200}\}|\([^()]{1,200}\))\s{0,9}=>|\bfunction\b[\s\w$]{0,40}\(([^()]{1,200})\)"
    r"|\bas\s{1,9}(\w{1,40})\s{0,9}:|\blambda\s{1,9}([\w, ]{1,60}):")
DEFINED = re.compile(  # function a(b) {…}, a = (b) => …, a: function (b) {…}, a(b) {…}, a = b => …, y def a(b):
    rf"(?<![\w$])(?:function\s{{0,9}}\*?\s{{0,9}})?([\w$]{{1,60}}){TYPE}"
    rf"(?:\s{{0,9}}[=:]\s{{0,9}}(?:async\b\s{{0,9}})?(?:function\b[\s\w$*]{{0,60}})?)?\s{{0,9}}"
    rf"(?:\(({INNER})\)(?:\s{{0,9}}:[^;{{}}=\n]{{1,99}})?\s{{0,9}}(?:=>|\{{)|(?<=[=:\s])([\w$]{{1,60}})\s{{0,9}}=>)"
    rf"|\bdef\s{{1,9}}(\w{{1,60}})\s{{0,9}}\(({INNER})\)")
# Lo que llega por una conexión que queda abierta
CONNECTS = re.compile(
    r"\bnew\s{1,9}WebSocket\s{0,9}\(|\bnet\s{0,9}\.\s{0,9}(?:connect|createConnection)\s{0,9}\("
    r"|(?<![\w$.])io(?:\.connect)?\s{0,9}\(|\b[\w$]{1,40}\.recv\s{0,9}\(\s{0,9}\w")
BRINGS = re.compile(f"{GETS.pattern}|{CONNECTS.pattern}")

# Lo que va entre un nombre y su «(»: «(0, eval)(», «["eval"](», «eval?.(», «eval.call(»
CLOSING = r"[\"'`\]\s)]{0,9}(?:\??\.\s{0,9}(?:call|apply|bind)?\s{0,9})?\("
RUNS = re.compile(
    rf"(?P<code>(?:(?<![\w$.])|{OBJECT}(?:\??\.|\[)\s{{0,9}})[\"'`]?(?:eval|Function){CLOSING}"
    rf"|\bFunction[\s)]{{0,9}}(?:\.\s{{0,9}}|\[\s{{0,9}}[\"'`])constructor{CLOSING}"
    r"|\.\s{0,9}constructor\s{0,9}\(\s{0,9}(?=[\"'`])|\bconstructor\s{0,9}\.\s{0,9}constructor\s{0,9}\("
    r"|\bvm\s{0,9}\.\s{0,9}(?:Script|compileFunction|SourceTextModule)\s{0,9}\(|\brunIn(?:This|New)?Context\s{0,9}\("
    r"|\bimport\s{0,9}\(\s{0,9}(?=[\"'`]data:\w{4,20}/\w{4,20}script)"
    r"|\bWorker\s{0,9}\((?=[^\n]{0,300}\beval\s{0,9}:\s{0,9}true)"
    r"|\._compile\s{0,9}\(|\b(?:instance_eval|class_eval|loadstring)\s{0,9}\((?!\s{0,9}&))"
    r"|(?P<exec>(?<![\w$.])(?<!def )exec\s{0,9}\()"
    r"|(?:(?<![\w$.])(?<!def )(?:execSync|execFile|execFileSync|spawn|spawnSync|shell_exec|passthru|system|popen|proc_open)"
    r"|\bchild_?[pP]rocess[\"')\]\s]{0,9}\.\s{0,9}(?:exec|spawn)\w{0,9}|\b(?:cp|Bun|shell|shelljs)\.(?:exec|spawn)\w{0,9}"
    r"|(?<![\w$.])execa\w{0,9}(?:\.\w{1,20})?|\bos\.(?:system|popen|startfile|exec\w{1,3}|spawn\w{1,4})|\bsubprocess\.\w{1,20}"
    r"|\b__import__\([^()\n]{1,40}\)\.\w{1,20})\s{0,9}\("
    r"|(?P<tagged>(?<![\w$.])(?:Bun\.)?(?:\$|execa)(?:\([^()\n]{0,200}\))?(?=`))")
MAY_RUN = re.compile(  # alguna parte de eso, aunque esté escrito con espacios o comentarios en el medio
    r"eval|Function|exec|spawn|runIn|_compile|\bvm\b|loadstring|constructor|system|passthru|open|startfile|subprocess|\$[(`]"
    r"|[wW]riteFile|WriteStream|Bun\.write|urlretrieve|Worker|data:\w{4,20}/|[fF]rom-?[sS]tring|ickle")
OF_ORDERS = re.compile(  # tiene una función que corre una orden
    r"child_process|subprocess|\bpty\b|\bbuiltins\b"
    r"|(?<![\w$])(?:system|popen|startfile|fork|posix_spawnp?|(?:exec|spawn)[lv]\w{0,3})\b")
OTHER_NAME = re.compile(  # e = eval
    rf"(?<![\w$.])([\w$]{{1,60}})\s{{0,9}}=\s{{0,9}}(?:{OBJECT}\.\s{{0,9}})?(?:eval|Function)(?=\s{{0,9}}(?:[;,)\n]|\Z))")
THEN = re.compile(rf"\.\s{{0,9}}then\s{{0,9}}\(\s{{0,9}}(?:{OBJECT}\.)?(?:eval|Function)\s{{0,9}}[,)]")
# Lo que alguien descargó: «r.data». Lo de un mensaje se llama igual, y no viene de internet
ANSWER = re.compile(r"\.\s{0,9}(?:(?:data|body|response|responseText)(?![\w$])|text\s{0,9}\()")
CLEAR_ANSWER = re.compile(
    r"(?<![\w$.])(?!(?:e|ev|evt|event|m|msg|message|this|self|node)\b)[\w$]{1,40}(?:\.\w{1,40}){0,3}"
    r"\.(?:data(?![\w$])|responseText\b|text\(\))")
USED = re.compile(r"((?<!\.)\.\s{0,9})?((?:[^\W\d]|\$)[\w$]*)")
ARMED = re.compile(r"[\s\[(]{0,9}[rbf]?[\"'`]")  # empieza con un texto escrito ahí
PAREN = re.compile(r"[()\"']")
FIRST = re.compile(  # exec(name), o spawn("node", ["-e", name])
    r"[\s(\[]{0,9}(?:await\s{1,9})?(?P<name>(?:[^\W\d]|\$)[\w$.]*)"
    r"|.{0,200}?[\"'`]-(?:l?c|e|p)[\"'`]\s{0,9},[\s(]{0,9}(?:await[\s(]{1,9}){0,3}(?P<after>(?:[^\W\d]|\$)[\w$.]*)"
    r"|\s{0,9}[\"'`][\w/]{0,20}(?:sh|node|python3?)[\"'`].{0,200}?\binput\s{0,9}[:=][\s(]{0,9}(?:await[\s(]{1,9}){0,3}"
    r"(?P<input>(?:[^\W\d]|\$)[\w$.]*)", re.S)
# Lo que no es un nombre que alguien puso: en Python, «new» y «default» sí lo son
SKIPPED = {True: PY_WORDS | {"self"}, False: JS_WORDS | frozenset(
    "of async undefined self module exports window global globalThis process require".split())}
AS_TYPE = re.compile(r"(?::|\bas|[<|])\s{0,9}\Z")  # y «string» no lo es después de esto
NAMES = r"\{[^{}=;]{1,200}\}|[\w$.]{1,100}"
ASSIGNS = rf"(?<![\w$.])({NAMES}){TYPE}\s{{0,9}}\+?=(?![=>])\s{{0,9}}(?:await\s{{1,9}})?"
ASSIGNED = re.compile(ASSIGNS + r"((?:(?:[^=;,\n]|=>)|,(?!\s*[\w$]{1,60}\s*=)){0,200})")
RETURNS = re.compile(r"\breturn\b\s{0,9}(?:await\s{1,9})?([^;\n]{1,200})")
FUNCTION = re.compile(  # la que da un valor sin decir «return», o cualquier otra
    r"(?:async\b\s{0,9})?(?:(?:\([^()]{0,300}\)|[\w$]{1,60})\s{0,9}=>\s{0,9}(?!\{)|(function\b|class\b|[^=\n]{0,300}=>))")
# Lo que recibe «resolve» es lo que da la promesa, y la función que la hizo
PROMISE = re.compile(
    r"\bnew\s{1,9}Promise\s{0,9}(?:<[^()]{0,200}>\s{0,9})?\(\s{0,9}(?:async\b\s{0,9})?(?:function\b[\s\w$]{0,40})?"
    r"\(?\s{0,9}([\w$]{1,60})")
# «promisify» hace una promesa de una función: lo que entrega es lo que recibe la última que le dan
PROMISIFIED = re.compile(
    r"\b(?:[\w$]{1,40}\.)?promisify\s{0,9}\(\s{0,9}(?:async\b\s{0,9})?(?:function\b[\s\w$]{0,40})?"
    r"\([^()]{0,200}?([\w$]{1,60})\s{0,9}\)")
RESOLVERS = re.compile(r"\bPromise\s{0,9}\.\s{0,9}withResolvers\b")
IS_UNPACKED = re.compile(rf"(?:\{{([^{{}}=]{{1,200}})\}}|([\w$.]{{1,100}})){TYPE}\s{{0,9}}=\s{{0,9}}\Z")
IS_ASSIGNED = re.compile(rf"(?<![\w$.])([\w$.]{{1,100}}){TYPE}\s{{0,9}}=\s{{0,9}}(?:await\s{{1,9}})?\Z")
MAX_INSIDE = 20  # promesas, una dentro de otra
MAX_ARMED = 1000  # letras del comienzo de una promesa, donde guarda su «resolve» con otro nombre
MAX_CHAIN = 20_000  # letras de una promesa, o de una llamada con todo lo que se le pide a lo que ella da
MAX_CHAINS = 2_000_000  # y todas las de un archivo
OPENING = re.compile(r"[^()\n;]{0,200}\(")
CHAIN = re.compile(r"[\s)]{0,99}\??\.\s{0,9}[\w$]{1,40}\s{0,9}(?=\()")  # a(b).then(c)
AS_NAME = re.compile(r"[\s)]{0,9}\bas\s{1,9}\w{1,40}\s{0,9}:")
ADDS = re.compile(  # a.push(b)
    rf"(?<![\w$])([\w$]{{1,60}})\s{{0,9}}\.\s{{0,9}}(?:push|unshift|append|extend)\s{{0,9}}\((?=({INNER})\))")
EMITS = re.compile(r"\.\s{0,9}(?:emit|dispatchEvent|postMessage|publish|next)\s{0,9}\((?=([^()]{0,300}))")
LISTENS = re.compile(  # r.on("data", (one) => …), x.onload = () => …, y load(a).then((code) => …)
    rf"(?<![\w$])([\w$]{{1,60}})\s{{0,9}}(?:\({INNER}\))?\s{{0,99}}\??\.\s{{0,9}}"
    r"(?:(?P<event>on[a-z]{0,30}|once|addEventListener|addListener|subscribe)|then|done|success|forEach|map)\s{0,9}[(=]")
# Lo que descarga una página del navegador, y los paquetes que se lo dan a Node
OF_A_PAGE = re.compile(r"\bXMLHttpRequest\b|\.(?:getJSON|getScript|ajax)\s{0,9}\(")
IN_NODE = re.compile(
    r"[\"'`](?:[\w@/.-]{0,60}xmlhttprequest[\w-]{0,20}|xhr2|jsdom|happy-dom)[\"'`]"
    r"|\bXMLHttpRequest\b[^;\n]{0,60}\b(?:require\s{0,9}\(|from\s{0,9}[\"'`])")
AS_FUNCTION = re.compile(r"\bfunction\s{1,9}\$\{[^{}`]{1,100}\}(?=\s{0,9}\()")  # `function ${name}(`
CALLED = re.compile(rf"(?<![\w$])([\w$]{{1,60}})\s{{0,9}}\((?=({INNER})\))")


class Reach(NamedTuple):
    """Hasta dónde se sigue lo que se descargó."""
    around: int  # letras, antes y después, donde un nombre es el mismo: un archivo que junta cientos de paquetes los repite
    short: int  # y uno de una o dos letras
    assigned: Pattern  # lo que recibe un nombre
    called: Pattern  # y una función


# Cerca, lo que se encuentra se sabe. Hasta el final del archivo es una duda: ahí el mismo nombre puede ser de otra cosa
NEAR = Reach(20_000, SHORT, ASSIGNED, CALLED)
ALL = 1_000_000_000
FAR = Reach(ALL, ALL, re.compile(ASSIGNS + r"([^=;\n]*(?:=>[^=;\n]*)*)"), re.compile(
    r"(?<![\w$])([\w$]{1,60})\s{0,9}\((?=([^()]*(?:\([^()]*\)[^()]*){0,3})\))"))
PASSED = re.compile(r"[(,]\s{0,9}(?:(?:this|self)\.)?([\w$]{1,60})\s{0,9}(?=[,)])")  # .then(name)
PART = re.compile(r"[\[\](){},]")
HIDDEN_ADDRESS = re.compile(r"(?<![\w+/=-])aHR0c(?:HM6Ly|DovL)[\w+/-]{4}")  # así empiezan «https://» y «http://» en base64
SERVER = re.compile(r"\w{2,9}://([^\s/\"']{1,300})")
FROM_ENVIRONMENT = re.compile(
    r"\b(?:process\.env|import\.meta\.env|os\.environ|os\.getenv|ENV)\b[.\[\"'`(\s]{1,5}([A-Za-z_]\w*)")
# Function("require", x): le da a un texto con qué usar la computadora. Nadie lo hace con uno que escribió ahí mismo
WITH_REQUIRE = re.compile(r"[^\"'`]{0,60}([\"'`])require\1\s{0,9},(.*)", re.S)
FILE = r"(?:open|readFile(?:Sync)?|read_text|read_bytes|Path)\s{0,9}\("
# Lo que casi siempre ejecuta un texto que no está escrito ahí. Si el archivo también descarga algo, puede ser eso
LOOSE = re.compile(
    r"\[\s{0,9}[\"'`]constructor[\"'`]\s{0,9}\]\s{0,9}(?:\?\.\s{0,9})?(?:\(|\[\s{0,9}[\"'`]constructor)"  # []["constructor"](a)
    rf"|[(,\[=:]\s{{0,9}}(?:{OBJECT}\.\s{{0,9}})?eval\s{{0,9}}(?:[,\];]|\)(?!\s{{0,9}}\())"  # [a].map(eval)
    r"|(?<![\w$.\"'`-])eval\s{0,9}\.\s{0,9}bind\b"
    r"|\brequireFromString\s{0,9}\(|[\"'`]require-from-string[\"'`]\s{0,9}\)|\bc?[pP]ickle\s{0,9}\.\s{0,9}loads?\s{0,9}\("
    r"|(?P<shell>\b(?:spawn|execFile|[pP]open)\w{0,9}\s{0,9}\(\s{0,9}\[?\s{0,9}"
    r"[\"'`][\w/.]{0,40}\b(?:(?:ba|z)?sh|node|python3?)[\"'`]"
    r"\s{0,9}\]?\s{0,9}(?:\)|,\s{0,9}(?:\{|std|\[\s{0,9}(?:[\"'`]-[is]?[\"'`]\s{0,9})?\])))")  # spawn("sh"), y se le escribe
WRITES_TO_IT = re.compile(r"(?<!process)\.\s{0,9}stdin\b|\bstdin\s{0,9}=")
IN_QUOTES = re.compile(rf"{STRING.pattern}|`[^`$\n]{{0,300}}`", re.S)
FROM_FILE = re.compile(rf"\b{FILE}")
AS_FILE = re.compile(rf"\b({FILE}[^\n]{{0,200}})\bas\s{{1,9}}(\w{{1,60}})")
WRITES = re.compile(
    r"\b(?:writeFile|createWriteStream|appendFile)|\bopen\s{0,9}\([^()\n]{0,200}[\"'][wax]b?\+?[\"']|\.write_(?:text|bytes)")
SAVES = re.compile(  # guarda algo en un archivo
    r"\b(?:(?P<value>(?:write|append|output)File(?:Sync)?|Bun\.write)|createWriteStream|(?P<both>urlretrieve))\s{0,9}\("
    r"|(?<![\w$.])open\s{0,9}\((?=[^()\n]{0,200}[\"'][wax]b?\+?[\"'])"
    r"|(?<![\w$])fs(?:p|Promises|\s{0,9}\.\s{0,9}promises)?\s{0,9}\.\s{0,9}open(?:Sync)?\s{0,9}\("
    r"(?![^()\n]{0,200},\s{0,9}[\"'`]rs?[\"'`])"
    r"|(?<![\w$.])openSync\s{0,9}\((?![^()\n]{0,200},\s{0,9}[\"'`]rs?[\"'`])"
    r"|(?P<own>\.\s{0,9}(?:write_(?:bytes|text)|open(?=\s{0,9}\(\s{0,9}(?:mode\s{0,9}=\s{0,9})?[\"'][wax][bt]?\+?[\"'])))"
    r"\s{0,9}\(")
MOVES = re.compile(  # y lo deja en otro lugar
    r"\b(?:rename|copyFile|cp|link|symlink|move|copy2?|copyfile|replace|renames)(?:Sync)?\s{0,9}\(")
FETCHES = re.compile(r"(?:\A|[\s;&|(`'\"/])(?:curl|wget|iwr|irm)[\s'\"]")  # una orden que descarga algo, y lo muestra
CLONES = re.compile(r"\bgit\b[^;&|\n]{1,100}\bclone\b")
OPENS = re.compile(rf"\b(?:require|import|fork|Worker|run_path)\s{{0,9}}\((?=({INNER})\))")  # y corre lo que hay en uno
FORKS = re.compile(r"\bfork\s{0,9}\(")
MAX_TOLD = 100  # archivos que recibe una función que los guarda
MAX_OPTIONS = 10_000  # letras de todas las que recibe Node en una variable. Con más, no se leen
MAX_SHOWN = 100  # veces que se usa el nombre de un texto, para ver si solo se muestra
LITERAL = re.compile(  # un texto o un número escritos ahí, o una lista de ellos
    rf"[\s\[(]{{0,9}}(?:(?:{STRING.pattern}|`[^`$]{{0,2000}}`|[\d.]{{1,20}})[\s+,]{{0,99}}){{1,50}}[\])]{{0,9}}"
    r"(?:\.join\([^()]{0,20}\))?\s{0,99}(?=[;,)}\n]|\Z)", re.S)
KNOWN_VALUE = re.compile(  # lo que ya sabe la Mac de la persona, aunque esté en una lista de nombres
    r"[\s\[(]{0,9}(?:process\.(?:execPath|argv0|argv\[0\]|platform|arch|pid|version)|sys\.executable|__dirname|__filename)"
    r"(?![\w$])")

EACH_OF = re.compile(  # for (const a of ["…", "…"])
    rf"\bfor\s{{0,9}}\(\s{{0,9}}(?:const|let|var)\s{{1,9}}([\w$]{{1,60}})\s{{1,9}}of\s{{0,9}}{LITERAL.pattern}", re.S)
IN_TEXT = re.compile(r"\\.|`|\$\{", re.S)
IN_CODE = re.compile(rf"{STRING.pattern}|[`{{}}]", re.S)


def until_closed(code: str, start: int) -> str:
    """Lo que hay hasta el paréntesis que cierra. Un texto puede tener uno, y una comilla también puede ser de otra cosa: /"/"""
    return _closed(code, start)[0]


def _closed(code: str, start: int) -> Tuple[str, int]:
    """Lo mismo, y cuántas letras se miraron para nada."""
    limit, looked = min(len(code), start + MAX_ARGUMENT), 0
    for skips in (True, False):
        depth, at = 1, start
        while depth and at < limit:
            found = PAREN.search(code, at, limit)
            at = found.end() if found else limit
            if found and found[0] in "()":
                depth += 1 if found[0] == "(" else -1
            elif found and skips:
                at = literal_at(code, found, limit)[1]
        if not depth:
            return code[start:at - 1], looked
        looked += at - start
    if limit < len(code):
        raise TooMuchWork
    return code[start:], looked


def _words(text: str, skips: Container[str]) -> Set[str]:
    """Los nombres que usa. De «a.b» son «a» y «.b»: cualquier cosa puede tener un «length»."""
    return {("." if one[1] else "") + one[2] for one in USED.finditer(text)
            if one[2] not in skips and not _is_type(text, one, 2)}


def _is_type(text: str, found: "re.Match[str]", group: int = 0) -> bool:
    return found[group] in ("string", "any") and bool(AS_TYPE.search(text, max(0, found.start() - 9), found.start()))


def _roots(text: str, skips: Container[str]) -> Set[str]:
    """De «a.b», solo «a»."""
    return {one[0] for one in ROOT.finditer(text) if one[0] not in skips and not _is_type(text, one)}


def _targets(text: str, skips: Container[str]) -> Set[str]:
    """Los nombres que reciben algo: de «a.b», solo «.b»."""
    return _words(text, skips) if text[0] == "{" or "." not in text else {"." + text.rpartition(".")[2]}


def _without_texts(code: str) -> str:
    """El código, y de un texto con acentos solo lo que va en «${…}»: las demás palabras no son nombres."""
    parts: List[str] = []
    inside: List[str] = []  # lo que está abierto: un texto, o una llave
    start = at = 0
    while True:
        is_text = inside[-1:] == ["`"]
        found = (IN_TEXT if is_text else IN_CODE).search(code, at)
        if not found:
            break
        at = found.end()
        if is_text and found[0] == "`" or found[0] == "}" and inside:
            inside.pop()
            if is_text:
                start = at
            elif inside[-1:] == ["`"]:
                parts += (code[start:found.start()], ") ")
        elif found[0] == "`":
            parts += (code[start:found.start()], " '' ")
            inside.append("`")
        elif found[0] in ("{", "${"):
            inside.append("{")
            if is_text:
                parts.append(" (")
                start = at
    return code if inside else "".join([*parts, code[start:]])


def _bare(text: str) -> str:
    """Sin lo que hay entre comillas, menos lo que puede tener un nombre adentro: f"{name}"."""
    return STRING.sub(lambda found: found[0] if "{" in found[0] else "''", text)


def _parts(text: str) -> List[str]:
    """Lo que va entre las comas, sin contar las de adentro de otro paréntesis."""
    parts, start, depth = [], 0, 0
    for found in PART.finditer(text):
        if found[0] == ",":
            if not depth:
                parts.append(text[start:found.start()])
                start = found.end()
        else:
            depth += 1 if found[0] in "[({" else -1
    return [*parts, text[start:]]


Asked = Dict[Ran, None]


class Promised(NamedTuple):
    """El código de una promesa."""
    start: int
    end: int
    targets: Set[str]  # los nombres que reciben lo que entrega


class Around(NamedTuple):
    """El código que rodea a una o varias descargas."""

    start: int
    end: int
    gets: List[int]
    names: Set[str]  # los que pueden tener lo que se descargó
    whole: Set[str]  # de esos, los que no son un texto armado con un pedazo suyo, como `npm install ${version}`
    short: int  # hasta dónde vale uno de una o dos letras
    skips: Container[str]  # lo que en ese lenguaje no es un nombre

    def has_answer(self, words: Set[str], place: int) -> bool:
        """Si alguno de esos nombres, que están en ese lugar, lo tiene."""
        return any(len(one.lstrip(".")) > 2 for one in words) or bool(words) and self.is_near(place)

    def is_near(self, place: int) -> bool:
        after = bisect(self.gets, place)
        return any(abs(place - one) <= self.short for one in self.gets[max(0, after - 1):after + 1])

    def has_get(self, start: int, end: int) -> bool:
        return bisect(self.gets, end) > bisect(self.gets, start - 1)

    def carries(self, value: str, place: int) -> bool:
        """Si ese valor tiene lo que se descargó."""
        return self.has_get(place, place + len(value)) or self.has_answer(_words(_bare(value), self.skips) & self.names, place)

    def grow(self, target: Set[str], value: str, place: int) -> None:
        """Esos nombres reciben ese valor. De una función, el que da."""
        head = FUNCTION.match(value)
        if head and head[1]:
            start = place + len(value) - len(value.lstrip("( "))
            if not self.has_get(start, start):  # fetch(a).then((b) => b.text()) no es una función
                return
            head = None
        used = _words(_bare(value[head.end():] if head else value), self.skips)
        gets = self.has_get(place, place + len(value))
        if gets or used & self.names and self.has_answer(used & self.names, place):
            self.names.update(target)
            if (gets or used & self.whole) and not ARMED.match(value):
                self.whole.update(target)


NOWHERE = Around(0, 0, [], set(), set(), 0, frozenset())


class Program:
    """El código de un archivo, ya sin comentarios."""

    def __init__(self, code: str, gets: List[int], asked: Optional[Asked] = None, work: Optional[Work] = None,
                 is_hash: bool = False) -> None:
        self.code, self.gets, self.work, self.skips = code, gets, work or Work(), SKIPPED[is_hash]
        self.asked: Asked = {} if asked is None else asked  # los archivos que corre
        self.files: Dict[str, str] = {}  # los nombres que tienen un archivo entero, y cómo se leyó
        self.saves: Dict[Tuple[int, int], int] = {}  # dónde dice la ruta de lo que guardó, y dónde lo guardó
        self.saves_any = False  # si son demasiadas
        self.harmless: Set[str] = set()  # las órdenes que ya se leyeron, y no ejecutan nada de lo que se descargó
        self.saved: Dict[FrozenSet[Tuple[int, int]], Dict[str, Source]] = {}  # las rutas que pueden tener esos archivos
        self.functions: Dict[str, List[Set[str]]] = {}  # los nombres con los que cada una recibe cada cosa
        self.defined: List[Tuple[int, str]] = []  # dónde empieza cada una
        self.promises: Dict[str, List[Promised]] = {}  # por el nombre de su «resolve»
        self.handed: Dict[str, Set[str]] = {}  # lo mismo, si se guardó con otro nombre: done = resolve
        self.received: Dict[Tuple[int, int], Set[str]] = {}
        self.chains = 0  # letras de las llamadas que se miraron
        self.reach = NEAR
        self.parts: Dict[Reach, List[Around]] = {}
        self.known: Optional[Dict[str, bool]] = None
        self.has_page: Optional[bool] = None  # si XMLHttpRequest es el de una página
        self.size = 0  # letras de lo que reciben las funciones que se miraron
        self.wasted = 0  # y las que se miraron para nada, porque una comilla de más no dejaba ver dónde termina
        self.is_whole = True  # si se terminó de mirar
        self.doubt: Optional[int] = None  # dónde una orden que corre parece ejecutar lo que descarga, y no se explicó
        self.reads = True  # si los archivos que lee son del repositorio: ninguno lo escribe él
        for found in DEFINED.finditer(code) if gets else ():
            name = found[1] or found[4]
            if name not in self.skips:
                self.defined.append((found.start(), name))
                parts = [_words(re.split("[=:]", part, 1)[0] if part.lstrip()[:1] != "{" else part, self.skips)
                         for part in _parts(found[2] or found[3] or found[5] or "")]
                parts = parts[1:] if found[4] and not parts[0] else parts  # el «self» de Python
                if found[4] and parts and parts[0] == {"this"}:  # puede ser lo mismo con otro nombre, o lo primero que recibe
                    parts = [one | other for one, other in zip(parts, [*parts[1:], set()])]
                known = self.functions.setdefault(name, [])
                known += [set() for _ in parts[len(known):]]
                for one, more in zip(known, parts):
                    one |= more
        for found in self._promises_in(code) if gets else ():
            place = found.start()
            named = IS_ASSIGNED.search(code, max(0, place - 200), place)
            name = self._function_at(place)
            targets = _targets(named[1], self.skips) if named else {name, "." + name}
            start = code.index("(", place) + 1
            end = start + len(until_closed(code[start:start + MAX_CHAIN], 0))
            self.promises.setdefault(found[1], []).append(Promised(place, end, targets))
            again = re.compile(rf"([\w$]{{1,60}})\s{{0,9}}=\s{{0,9}}{re.escape(found[1])}\s{{0,9}}(?:[;,\n}}]|\Z)")
            for other in again.finditer(code, start, min(end, start + MAX_ARMED)):
                self.handed.setdefault(other[1], set()).update(targets)
        for found in islice(RESOLVERS.finditer(code), MAX_USES) if gets else ():
            named = IS_UNPACKED.search(code, max(0, found.start() - 300), found.start())
            if named and named[1]:  # { promise: a, resolve }
                pairs = (one.partition(":") for one in named[1].split(","))
                names = {key.strip(): (other or key).strip() for key, _, other in pairs}
                if names.get("resolve") and names.get("promise"):
                    self.handed.setdefault(names["resolve"], set()).add(names["promise"])
            elif named:
                self.handed.setdefault("resolve", set()).add(".promise")

    @staticmethod
    def _promises_in(code: str) -> "List[re.Match[str]]":
        """En orden. Las que pasan del máximo quedan en la duda."""
        return sorted((found for one in (PROMISE, PROMISIFIED) for found in islice(one.finditer(code), MAX_USES)),
                      key=lambda found: found.start())

    def _function_at(self, place: int) -> str:
        """La última que se escribió antes de ese lugar."""
        return self.defined[max(0, bisect(self.defined, (place, "")) - 1)][1] if self.defined else ""

    def _promised_by(self, name: str, place: int) -> Set[str]:
        """Los nombres que reciben lo que entrega ese «resolve»."""
        promises = self.promises.get(name, [])
        after = bisect(promises, (place + 1,))
        return next((one.targets for one in reversed(promises[max(0, after - MAX_INSIDE):after]) if place <= one.end),
                    self.handed.get(name, set()))

    def _receive(self, place: int, end: int = 0) -> Set[str]:
        """Los nombres con los que reciben algo las funciones que hay en la llamada que empieza ahí, con lo que se le pide a lo
        que ella da: a(b).then(c)"""
        if (place, end) not in self.received:
            names: Set[str] = set()
            if self.chains > MAX_CHAINS:
                self.is_whole = False
                return names
            last = end or self._end_of_chain(place)
            self.chains += last - place
            for found in GIVEN.finditer(self.code, place, last):
                names |= _words(found[found.lastindex or 0], self.skips)
            for found in PASSED.finditer(self.code, place, last):
                names.update(self._promised_by(found[1], found.start()), *self.functions.get(found[1], ()))
            self.received[place, end] = names
        return self.received[place, end]

    def _end_of_chain(self, place: int) -> int:
        text, at = self.code[place:place + MAX_CHAIN], 0
        opening = OPENING.match(text)
        while opening:
            at = opening.end() + len(until_closed(text, opening.end())) + 1
            after = CHAIN.match(text, at)
            opening = OPENING.match(text, after.end()) if after else None
        named = AS_NAME.match(text, at)
        return place + min(len(text), named.end() if named else at)

    def _told(self, around: Around) -> Dict[str, Set[int]]:
        """Las funciones que le pasan la respuesta a una que recibieron, y cuál de las que reciben es."""
        told = {found[1] for found in self.reach.called.finditer(self.code, around.start, around.end)
                if around.carries(found[2], found.start(2))}
        return {name: {index for index, one in enumerate(parts) if one & told}
                for name, parts in self.functions.items() if len(name) > 2 and any(one & told for one in parts)}

    def argument(self, start: int) -> str:
        """Lo que recibe la función que se llama ahí."""
        if self.size > MAX_ARGUMENTS or self.wasted > MAX_WASTED:
            raise TooMuchWork
        self.size += MAX_ARGUMENT  # si no cierra, se buscó hasta ahí
        argument, looked = _closed(self.code, start)
        self.wasted += looked
        self.size += len(argument) - MAX_ARGUMENT
        return argument

    def at(self, place: int) -> Around:
        """El código que rodea a las descargas que están cerca de ese lugar."""
        if self.reach not in self.parts:
            self.parts[self.reach] = list(self._around())
        return next((one for one in self.parts[self.reach] if one.start <= place <= one.end), NOWHERE)

    def is_same(self, name: str, one: int, other: int) -> bool:
        """Si un nombre puede ser el mismo en dos lugares del código."""
        return len(name) > 2 or abs(one - other) <= self.reach.short

    def _around(self) -> Iterator[Around]:
        """Cada parte del código donde hay descargas, en orden. Las que se tocan son una sola."""
        gets, size = self.gets, self.reach.around
        while gets:
            count = next((one for one in range(1, len(gets)) if gets[one] - gets[one - 1] > 2 * size), len(gets))
            around = Around(max(0, gets[0] - size), gets[count - 1] + size, gets[:count], set(), set(), self.reach.short,
                            self.skips)
            self._follow(around)
            yield around
            gets = gets[count:]

    def _follow(self, around: Around) -> None:
        """Los nombres por los que pasa lo que se descargó."""
        code, names, reach = self.code, around.names, self.reach
        for place in around.gets:
            names |= self._receive(place)
        around.whole.update(names)
        for _ in range(MAX_ROUNDS):
            size = len(names) + len(around.whole)
            for found in reach.assigned.finditer(code, around.start, around.end):
                around.grow(_targets(found[1], self.skips), found[2], found.start(2))
            for found in ADDS.finditer(code, around.start, around.end):
                around.grow({found[1]}, found[2], found.start(2))
            for found in RETURNS.finditer(code, around.start, around.end) if self.defined else ():
                name = self._function_at(found.start())
                around.grow({name, "." + name}, found[1], found.start(1))
            for found in reach.called.finditer(code, around.start, around.end) if (
                    self.functions or self.promises or self.handed) else ():
                if code.endswith("def ", 0, found.start()):  # ahí se escribe, y con «self» cada nombre le daría al que sigue
                    continue
                promised = self._promised_by(found[1], found.start())
                if promised:
                    around.grow(promised, found[2], found.start(2))
                if found[1] in self.functions:
                    place = found.start(2)
                    for target, value in zip(self.functions[found[1]], _parts(found[2])):
                        around.grow(target, value, place)
                        place += len(value) + 1
            self._listen(around)
            if len(names) + len(around.whole) == size:
                return
        self.is_whole = False

    def _listen(self, around: Around) -> None:
        """Las funciones que reciben la respuesta de un nombre que la tiene, o de una que se la pasa."""
        code, names = self.code, around.names
        is_sent = any(around.carries(found[1], found.start(1)) for found in EMITS.finditer(code, around.start, around.end))
        for found in LISTENS.finditer(code, around.start, around.end):
            if is_sent and found["event"] or around.has_answer({found[1], "." + found[1]} & names, found.start()):
                place = found.start()
                new = self._receive(place, 0 if found[0][-1] == "(" else found.end() + 60)
                names |= new
                around.whole.update(new)
        told = self._told(around)
        for found in CALLED.finditer(code, around.start, around.end) if told else ():
            for index in told.get(found[1], ()):
                parts = _parts(until_closed(code[found.end():found.end() + MAX_CHAIN], 0))
                part = parts[index].strip() if index < len(parts) else ""
                given = GIVEN.match(part)
                new = (_words(given[given.lastindex or 0], self.skips) if given else set()).union(*self.functions.get(part, ()))
                names |= new
                around.whole.update(new)

    def is_page(self, around: Around) -> bool:
        """Si lo que se descarga ahí solo se puede descargar en una página: eso no corre en la Mac."""
        if self.has_page is None:
            self.has_page = not IN_NODE.search(self.code)
        return self.has_page and bool(around.gets) and all(OF_A_PAGE.match(self.code, one) for one in around.gets)

    def is_unknown(self, argument: str) -> bool:
        """Si lo que se ejecuta no está escrito en este archivo, ni sale de otro del repositorio."""
        if self.known is None:
            self.reads = not WRITES.search(self.code)
            for found in AS_FILE.finditer(self.code):
                self.files[found[2]] = found[1]
            self.known = dict.fromkeys(self.files, self.reads)
            for found in ASSIGNED.finditer(self.code):
                is_file = bool(FROM_FILE.search(found[2]))
                is_known = (bool(LITERAL.match(self.code, found.start(2)))
                            or bool(KNOWN_VALUE.match(self.code, found.start(2))) or self.reads and is_file)
                file = found[2] if is_file else next(
                    (self.files[one] for one in ROOT.findall(found[2]) if one in self.files), "") if self.files else ""
                for name in ROOT.findall(found[1]):
                    if file:
                        self.files[name] = file
                    self.known[name] = is_known and self.known.get(name, True)
            for found in EACH_OF.finditer(self.code):
                self.known.setdefault(found[1], True)
        if self.reads and FROM_FILE.search(argument):
            return False
        names = _roots(STRING.sub("''", _without_texts(argument)), self.skips)
        return any(not self.known.get(name) for name in names)


def _ask_file(program: Program, argument: str, language: str) -> None:
    """Anota el archivo que el programa lee entero y ejecuta: eval(fs.readFileSync("a.md"))"""
    program.is_unknown("")  # ya se sabe qué tiene cada nombre
    for text in dict.fromkeys((argument, *(program.files.get(name, "") for name in ROOT.findall(STRING.sub("''", argument))))):
        if FROM_FILE.search(text):
            whole = ""
            for found in IN_QUOTES.finditer(text):
                name = found[0][1:-1]
                whole = whole and f"{whole}/{name}"[:MAX_PATH + 1] or name  # path.join(__dirname, "a", "b.md")
                program.work(NOTE + len(name) + len(whole))
                program.asked.update({Ran("", name, language): None, Ran("", whole, language): None})


def _is_code_of(argument: str, place: int, around: Around, is_hidden: bool, end: int = 0) -> bool:
    """Si lo que se ejecuta como código es algo que se descargó. Un texto entre comillas no lo es, diga lo que diga. `end` es
    dónde empieza lo que recibe, si se busca también una orden que descargue algo."""
    bare = STRING.sub(lambda text: "'https:'" if text[0][1:5] == "http" else "''", argument)
    words = _words(bare, around.skips)
    answer = (ANSWER if around.gets else CLEAR_ANSWER).search(bare)
    has_get = around.has_get(end, end + len(argument)) if end else False
    return bool(answer or has_get or BRINGS.search(bare) or is_hidden and words
                or around.has_answer(words & around.names, place))


class Place(NamedTuple):
    """Un lugar donde se ejecuta un texto."""
    start: int
    end: int  # donde empieza lo que recibe
    kind: str  # "code", "renamed" si tiene otro nombre, "command", o "tagged" para $`…`


def _some(pattern: Pattern, code: str, counts: Callable[[int], bool]) -> "Iterator[re.Match[str]]":
    """Los que cuentan, hasta uno más de los que se miran."""
    return islice((found for found in pattern.finditer(code) if counts(found.end() - 1)), MAX_USES + 1)


CALLS = re.compile(  # go(…), y cp.exec(…)
    r"(?<![\w$.])([\w$]{1,60})(\.(?:exec|spawn|run|call|check_|system|popen|Popen)\w{0,20})?\s{0,9}\(")


# Escribir una función que se llama «eval» no es llamarla: function eval(a), y { eval(a) {…} } en una clase o en un objeto. Con
# un paréntesis, una comilla o una barra en lo que recibe no se cree: se podría elegir dónde parece que cierra. En otra línea,
# «{» es un bloque, y lo de antes sí la llama
AFTER_FUNCTION = re.compile(r"(?<![\w$#])function\s{0,9}\*?\s{0,9}\Z")
AS_METHOD = re.compile(r"(?:\b(?:async|static|get|set|public|private|protected|override)\b\s{0,9}){0,4}\*?\s{0,9}\Z")
IS_NAMED = re.compile(r"[\w$]{1,60}\s{0,9}\(\Z")
WITH_BODY = re.compile(
    r"[^()\"'`/;]{0,300}\)(?P<type>[ \t]{0,9}:[ \t]{0,9}(?!(?:class|function|new|async|await)\b)\w[\w<>\[\]|., ]{0,60})?"
    r"[ \t]{0,9}\{")


def _is_written(code: str, place: Place) -> bool:
    """Si ahí se escribe esa función, en JavaScript."""
    if not IS_NAMED.match(code, place.start, place.end):
        return False
    before = code[max(0, place.start - 100):place.start]
    named = AFTER_FUNCTION.search(before)
    if named:
        return before[:named.start()].rstrip()[-1:] != "."
    body, method = WITH_BODY.match(code, place.end), AS_METHOD.search(before)
    if not body or not method:
        return False
    start = place.start - len(before) + method.start()
    last = code[max(0, start - BEFORE):start].rstrip()[-1:]  # antes puede haber un comentario, y ahora son espacios
    return last in ("{", "}", ";", ",") and not (body["type"] and last == ",")


def _places(code: str, is_hash: bool, counts: Callable[[int], bool], short: int = NEAR.short, is_js: bool = False
            ) -> List[Place]:
    """Los lugares donde se ejecuta un texto, en orden. También si la función tiene otro nombre en este archivo."""
    places = [Place(found.start(), found.end(), "tagged" if found["tagged"] else (
        # en Python, exec ejecuta código. En Node, una orden
        "code" if found["code"] or found["exec"] and is_hash else "command"))
        for found in _some(RUNS, code, counts) if not (is_hash and found["tagged"])]  # en Ruby y en Perl, «$`» es una variable
    places = [one for one in places if not _is_written(code, one)] if is_js else places
    names, modules = names_of(RENAMED, code) - SKIPPED[is_hash], names_of(MODULES, code)
    others = {one[1]: one.start() for one in OTHER_NAME.finditer(code) if one[1] not in ("eval", "Function")}
    known = {one.end for one in places}

    def renamed() -> Iterator[Place]:
        for one in CALLS.finditer(code):
            is_command = one[1] in (modules if one[2] else names)
            is_code = not one[2] and one[1] in others and (len(one[1]) > 2 or abs(one.start() - others[one[1]]) <= short)
            place = Place(one.start(), one.end(), "command" if is_command else "renamed")
            if (is_command or is_code) and one.end() not in known and counts(one.end() - 1) and not (
                    is_js and _is_written(code, place)):
                yield place

    return sorted([*places, *islice(renamed(), MAX_USES + 1)]) if names or modules or others else places


def asked_by(commands: Commands) -> Asked:
    """Los archivos que un script corre con una Terminal, con Node o con Python, también desde un programa escrito ahí."""
    _running_in(commands)
    return {one: None for one in commands.words if one.language}


def _running_in(commands: Commands) -> List[Written]:
    """Los programas escritos en las órdenes que ejecutan lo que descargan. Los archivos que corren quedan con los demás."""
    if commands.running is None:
        commands.running = []
        for program in commands.programs:
            try:
                found = runs_download(program.text, program.language in WITH_HASH, asked=commands.words, work=commands.work,
                                      language=LANGUAGE.get(program.language, ""))
            except TooMuchWork:
                found = Found("", 0, False)
            if commands.work.is_over:  # se gastó en todo el archivo, y no por este
                commands.is_whole = False
            # Nadie escribe en una orden algo tan largo
            if found.code == "runs_download" or not found.is_whole and not commands.work.is_over:
                commands.running.append(program)
    return commands.running


def _is_dangerous(command: str, work: Work, program: Optional[Program] = None, saved: Optional[Dict[str, Source]] = None,
                  place: int = 0) -> bool:
    if program and command in program.harmless:
        return False
    commands = Commands(command, saved=saved, work=work)
    if program:
        program.asked.update(asked_by(commands))
        program.doubt = place if commands.doubts and program.doubt is None else program.doubt
    is_download = any(
        one.kind != "saved" or not program or program.is_same(one.text, one.place, place) for one in commands.dangers)
    is_dangerous = is_download or bool(_running_in(commands))
    if not is_dangerous and not commands.is_whole:
        raise TooMuchWork
    if program and not is_dangerous and not commands.dangers:
        program.harmless.add(command)
    return is_dangerous


IN_PATTERN = tuple(")]}+*?\\")  # `^[a-z]+$` termina igual que empieza $`ls`


def _is_command_of(program: Program, argument: str, place: Place, texts: Texts, saved: Dict[str, Source]) -> bool:
    """Si la orden que se ejecuta es algo que se descargó, o si ella misma ejecuta lo que descarga. `saved` son los archivos
    donde el programa guardó algo que descargó."""
    around = program.at(place.start)
    if place.kind == "tagged":
        try:
            return _is_dangerous(tagged(texts.code, place.end), program.work, program, saved, place.start)
        except TooMuchWork:
            if texts.code[place.start - 1:place.start] in IN_PATTERN:
                return False
            raise
    first = FIRST.match(argument)
    if first:
        start = first.start(str(first.lastgroup))
        words = _words(first[str(first.lastgroup)], program.skips)
        if around.has_answer(words & around.whole, place.start) or BRINGS.match(argument, start) or around.has_get(
                place.end + start, place.end + start):
            return True
    return any(_is_dangerous(command, program.work, program, saved, place.start) for command in texts.commands(place.end))


def _saved_in(program: "Program", texts: Texts, counts: Callable[[int], bool], values: Optional[Orders] = None
              ) -> Tuple[Dict[str, Source], Optional[int]]:
    """Los archivos donde el código guarda algo que descargó, con cada forma de nombrarlos, y dónde los carga como un
    programa. Con `values`, también los que recibe la función que lo guarda."""
    code = program.code
    saved: Dict[str, Source] = {}
    names: Dict[str, int] = {}  # y dónde se guardó cada uno
    looked: Set[str] = set()  # los que recibe una función, y ya se miró qué le dan
    for found in _some(SAVES, code, counts) if program.gets else ():
        place = found.start()
        if found["own"]:  # Path("a").write_bytes(b)
            span = values.asked(place) if values else (0, 0)
            if span[1] > span[0]:
                program.saves[span] = place
            continue
        around = program.at(place)
        try:
            parts = _parts(program.argument(found.end()))[bool(found["both"]):]  # urlretrieve(address, file)
        except TooMuchWork:
            program.is_whole = False
            continue
        if found["value"]:
            is_download = len(parts) > 1 and (_is_code_of(parts[1], place, around, False) or values is not None and (
                not values.is_content_told(found.end(), 1)))
        else:
            is_download = bool(found["both"] or values) or around.is_near(place)
        name = parts[0].strip() if parts else ""
        if not is_download or not name:
            continue
        files = [(name, _path_at(program, texts, found.end(), int(bool(found["both"]))), place)]
        told = values.told_to(name) if values and name not in looked else []
        looked.add(name)
        if len(told) > MAX_TOLD:
            program.saves_any = True
        for start, end in told[:MAX_TOLD]:
            files.append((code[start:end].strip(), _path_at(program, texts, start), start))
        for index, (name, path, place) in enumerate(files):
            begin = code.index(name, place if index else found.end())
            program.saves[begin, begin + len(name)] = place
            if not path.endswith(".json"):  # require("a.json") no corre nada
                names.update({one: place for one in (name.strip("\"'`"), path) if one})
            for one in (path, "${" + name + "}", "{" + name + "}"):
                saved[one] = Source("saved", place, name)
    for found in filter(lambda one: counts(one.end() - 1), OPENS.finditer(code)) if names else ():
        part = _parts(found[1])[0].strip()
        for one in (part.strip("\"'`"), *ROOT.findall(STRING.sub("''", part))):
            if one in names and program.is_same(one, names[one], found.start()):
                return saved, found.start()
    return saved, None


def _path_at(program: Program, texts: Texts, place: int, index: int = 0) -> str:
    """La ruta que se lee ahí. Si no se pudo, vacía: el archivo guardado puede ser cualquiera."""
    try:
        return (texts.words(place)[index:] or [""])[0]
    except TooMuchWork:
        program.saves_any = True
        return ""


CALLED_LATER = re.compile(r"\s{0,99}[(\[.`=,]")
BEFORE_VALUE = ("(", "[", ",", "=", ":", ">")
WITH_HASH = {"python", "pypy", "ruby", "perl"}
LANGUAGE = {**dict.fromkeys(("node", "nodejs", "bun", "deno"), "js"), **dict.fromkeys(("tsx", "ts-node"), "ts"),
            **dict.fromkeys(("python", "pypy"), "py")}
DOWNLOADS = re.compile(r"\b(?:curl|wget|nc|iwr|irm|base64|xxd|openssl|git|npx)\b|/dev/tcp")
MAY_RUN_A_FILE = re.compile(  # la orden que corre uno por su ruta, o con un programa que lo lee
    r"(?:\A|[;&|(\n]|\bexec\s)\s{0,9}[\"']?[^\s;&|()]{0,300}[/$]"
    r"|(?<![\w-])(?:\.|source|sudo|env|xargs|open|bun|deno|node|nodejs|tsx|(?:ba|z|da|k)?sh|python[\d.]{0,4}"
    r"|perl|ruby|php|osascript)[\"']?\s")
BRINGS_OR_MOVES = re.compile(rf"{DOWNLOADS.pattern}|\b(?:mv|cp|ln|install|rsync|ditto|cat|tee|dd)\b")
SHOWS = re.compile(  # una función que solo muestra lo que recibe
    r"(?:\bconsole\s{0,9}\.\s{0,9}\w{1,20}"
    r"|\b\w{0,20}(?:print|echo|log|warn|error|info|debug|Error|Exception|write|help|usage)\w{0,20})\s{0,9}\Z")
BRACKET = re.compile(r"[()\[\]{};]")
BEFORE = 2000  # letras donde empieza la instrucción que tiene un texto
KEPT = re.compile(r"(?<![\w$.])([\w$]{1,60})\s{0,9}(?:=|\.\s{0,9}push)\Z")  # a = ["…", "…"], y a.push("…")


def _is_shown(code: str, place: int) -> bool:
    """Si es parte de lo que recibe una función que solo muestra: console.error(chalk.bold("…"))"""
    before = _masked(code, place)
    depth = 0
    for found in reversed(list(BRACKET.finditer(before))):
        if found[0] in ")]}":
            depth += 1
        elif depth:
            depth -= found[0] != ";"
        elif found[0] == ";" or found[0] == "{" and before[:found.start()].rstrip()[-1:] not in "([,:=":  # ({a: "…"})
            return False
        elif found[0] == "(" and SHOWS.search(before, max(0, found.start() - 70), found.start()):
            return True
    return False


def _masked(code: str, place: int) -> str:
    """Lo que hay antes de ese lugar, con «_» en los textos."""
    return STRING.sub(lambda found: "_" * len(found[0]), code[max(0, place - BEFORE):place])


def _is_only_shown(code: str, place: int) -> bool:
    """Lo mismo, o si es de un nombre que solo se usa para eso."""
    if _is_shown(code, place):
        return True
    kept = KEPT.search(_masked(code, place).rstrip("_,+ \t\n").rstrip("[( \t\n")[-100:])
    if not kept:
        return False
    used = re.compile(rf"(?<![\w$.]){re.escape(kept[1])}(?![\w$])(?!\s{{0,9}}(?:=(?!=)|\.\s{{0,9}}push\b))")
    places = [found.start() for found in islice(used.finditer(code), MAX_SHOWN + 1)]
    return 0 < len(places) <= MAX_SHOWN and all(_is_shown(code, one) for one in places)


def _written(code: str, work: Work) -> Optional[int]:
    """Dónde hay un texto que, si fuera una orden, ejecutaría lo que descarga."""
    found, looked = QUOTED.search(code), 0
    while found:
        text, end = literal_at(code, found, len(code))
        if DOWNLOADS.search(text):
            looked += 1
            if looked > MAX_USES or len(text) > MAX_ARGUMENT:
                raise TooMuchWork
            if _is_dangerous(text, work) and not _is_only_shown(code, found.start()):
                return found.start()
        found = QUOTED.search(code, max(end, found.end()))
    return None


SPACE = re.compile(r"\s+")
GAP = re.compile(r"\s{4,}|(?<=[\w$\])\"'`])(?:/\*|//|\\\n)")


def _squeezed(code: str, is_hash: bool) -> Tuple[str, Callable[[int], int], Callable[[int], int]]:
    """El código sin espacios de más ni comentarios pegados a una palabra, eval/* a */(b), cómo volver de un lugar de ese texto
    al del archivo, y cómo ir de uno del archivo al de ese texto."""
    parts: List[str] = []
    shorts, removed = array("L", [0]), array("L", [0])  # desde cada lugar, cuántas letras faltan
    copied = 0
    size = 0
    for found in GAP.finditer(code):
        start = at = found.start()
        if start < copied:
            continue
        while True:
            space = SPACE.match(code, at)
            at = space.end() if space else at
            mark = code[at:at + 2]
            if mark == "\\\n":  # la línea sigue en la otra
                at += 2
                continue
            if is_hash or mark not in ("/*", "//"):
                break
            end = code.find("*/" if mark == "/*" else "\n", at + 2, at + MAX_COMMENT)
            if end < 0 and mark == "/*" and RUNNER.search(code, max(0, start - 40), start):
                raise TooMuchWork
            # Un texto también puede tener «/*»: si hay código que importa, no se quita
            if end < 0 or MAY_RUN.search(code, at, end) or GETS.search(code, at, end) or (
                    mark == "//" and not CALLED_LATER.match(code, end)):
                break
            at = end + 2 * (mark == "/*")
        if at - start > 3 and (code[start - 1:start] in BEFORE_VALUE or CALLED_LATER.match(code, at)):
            parts += (code[copied:start], "\n" if "\n" in code[start:at] else " ")
            size += start - copied + 1
            copied = at
            shorts.append(size)
            removed.append(at - size)
    wholes = array("L", map(add, shorts, removed))

    def forth(place: int) -> int:
        index = bisect(wholes, place)
        return min([place - removed[index - 1], *shorts[index:index + 1]])
    return "".join([*parts, code[copied:]]), lambda place: place + removed[bisect(shorts, place) - 1], forth


def _always(_: int) -> bool:
    return True


def _all_that_run(code: str, runs: List[Place], counts: Callable[[int], bool]) -> Callable[[int], bool]:
    """Lo que cuenta, y además los textos que se ejecutan como código: eval("…"), y también si primero se les dio un nombre."""
    texts = Texts(code)
    runs = [one for one in runs[:MAX_USES] if one.kind == "code"]
    texts.prepare(one.end for one in runs)
    starts, ends = array("L", [0]), array("L", [0])
    for start, end in sorted({region for one in runs for region in texts.regions(one.end)}):
        starts.append(start)
        ends.append(max(end, ends[-1]))
    return lambda place: counts(place) or place < ends[bisect(starts, place) - 1]


def _is_hidden(code: str, environment: Container[str]) -> bool:
    return bool(HIDDEN_ADDRESS.search(code)) or any(name in environment for name in FROM_ENVIRONMENT.findall(code))


class Found(NamedTuple):
    code: str  # vacío, si no se encontró nada
    place: int
    is_whole: bool = True  # si se terminó de mirar


NOTHING = Found("", 0)


def runs_download(code: str, is_hash: bool, environment: Container[str] = (), runs_alone: bool = False,
                  bare: str = "", asked: Optional[Asked] = None, work: Optional[Work] = None,
                  language: Optional[str] = None) -> Found:
    """Dónde el código ejecuta un texto que descargó, o puede ser que lo haga, con el código de cada cosa. `environment` son
    las variables que tienen una dirección en un .env del repositorio, y `bare` el mismo código con «_» en los textos, si lo que
    dicen no cuenta. En `asked` quedan los archivos que corre. `language` es el que entiende `Values`: "js", "ts", "py", o
    vacío si es otro. None si ahí no se busca qué recibe cada nombre."""
    is_js = language in ("js", "ts")
    whole = code
    code, back, forth = _squeezed(code, is_hash)
    runs = _places(code, is_hash, (lambda place: bare[back(place)] == code[place]) if bare else _always, is_js=is_js)
    counts = _all_that_run(code, runs, lambda place: bare[back(place)] == code[place]) if bare else _always
    runs = _places(code, is_hash, counts, is_js=is_js) if bare else runs
    then = next(_some(THEN, code, counts), None)
    if not runs and not then and not SAVES.search(code) and not LOOSE.search(code) and not (
            language and (OF_ORDERS.search(code) or MAY_HAVE_ONE.search(code))):
        return NOTHING
    texts = Texts(code)
    try:
        texts.prepare(one.end for one in runs[:MAX_USES] if one.kind == "command")
    except TooMuchWork:
        is_prepared = False
    else:
        is_prepared = True
    fetches = [_fetches(code, texts, one) for one in runs[:MAX_USES] if is_prepared]
    downloads = sorted([*(found.start() for found in _some(GETS, code, counts)), *(
        one.start for one, is_one in zip(runs, fetches) if is_one)])
    if then and downloads:
        return Found("runs_download", back(then.start()))
    gets = sorted([*downloads, *(found.start() for found in _some(CONNECTS, code, counts))])
    program = Program(code, gets[:MAX_USES], asked, work, is_hash)
    saves = [found.end() for found in _some(SAVES, code, counts)] if gets else []
    program.is_whole = max(map(len, (runs, gets, saves))) <= MAX_USES and is_prepared and None not in fetches
    try:
        texts.prepare(saves[:MAX_USES])
    except TooMuchWork:
        program.is_whole = False
    known = Known(bool(downloads) and _is_hidden(code, environment), bool(downloads), runs_alone, is_hash)
    values = Orders(code, language, is_hash, (whole, forth)) if language is not None else None
    found, place = _first_run(program, texts, runs[:MAX_USES], known, counts)
    if not found and downloads:
        writes = WRITES_TO_IT.search(code)
        loose = next((one for one in _some(LOOSE, code, counts) if writes or not one["shell"]), None)
        found, place = ("may_run_download", loose.start()) if loose else (found, place)
    only_files = False
    if not found and values and not gets:
        gets, only_files = _brought_by_name(code, runs, values)
    if not found and gets:
        runs = _places(code, is_hash, counts, FAR.short, is_js)
        try:
            found, place = _look_far(program, texts, runs, known._replace(runs_alone=False), counts, values,
                                    only_files)
        except (RecursionError, TooMany):  # lo que corre depende de miles de cosas, una dentro de otra
            found, place = "may_run_download", runs[0].start if runs else gets[0]
    return Found(found, back(place), program.is_whole)


def _brought_by_name(code: str, runs: List[Place], values: Orders) -> Tuple[List[int], bool]:
    """Dónde corre una orden que descarga algo, si no está escrita en la llamada: run("curl …"), y for (const a of ["curl …"]).
    Y si solo deja archivos, como «git clone»."""
    if not values.language or not runs or not FETCHES.search(code) and not CLONES.search(code):
        return [], False
    clones: List[int] = []
    try:
        for run in runs[:MAX_USES]:
            for order in values.orders(run.end, ()) if run.kind == "command" else ():
                if FETCHES.search(order):
                    return [run.start], False
                clones += [run.start] * bool(CLONES.search(order))
    except (RecursionError, TooMany):
        return [runs[0].start], False
    if values.left <= 0:  # lo que falta leer puede ser una
        return [runs[0].start], False
    return clones[:1], True


def _look_far(program: Program, texts: Texts, runs: List[Place], known: "Known", counts: Callable[[int], bool],
              values: Optional[Orders], only_files: bool = False) -> Tuple[str, int]:
    """Lo mismo hasta el final del archivo, y con lo que recibe cada nombre. Lo que se encuentra así es siempre una duda. Con
    `only_files`, si lo que descarga solo puede ser un archivo: una orden que no se sabe cuál es no puede ser eso."""
    program.reach, program.size, texts.read = FAR, 0, 0
    handed: List[int] = []
    if values and values.language and OF_ORDERS.search(program.code):
        others, ends = runners_in(values.names), {one.end for one in runs}
        runs = sorted([*runs, *(
            Place(start, end, "command") for start, end in others.calls if end not in ends and counts(end - 1))])
        handed = [one for one in others.handed if counts(one)]
    program.is_whole = program.is_whole and len(runs) <= MAX_USES
    runs = runs[:MAX_USES]
    found, place = _first_run(program, texts, runs, known, counts, values)
    if found or handed:
        return "may_run_download", place if found else handed[0]
    if not values or only_files:
        return "", 0
    forked = next((one.start() for one in _some(FORKS, program.code, counts) if not values.are_options_told(one.end())), None)
    if forked is not None:
        return "may_run_download", forked
    # Una orden que descarga no recibe lo que ella misma da. Y primero lo que corre como código: puede cambiar un nombre
    runs = sorted((one for one in runs if program.gets != [one.start]), key=lambda one: one.kind == "command")
    while True:
        unknown = next((one.start for one in runs if not _is_told(values, one)), None)
        if unknown is not None:
            return "may_run_download", unknown
        if values.is_settled():
            break
    other = _in_another_way(program, values, [one.end() for one in _some(MOVES, program.code, counts)][:MAX_USES])
    return ("", 0) if other is None else ("may_run_download", other)


def _in_another_way(program: Program, values: Orders, moves: List[int]) -> Optional[int]:
    """Dónde corre algo que no se sabe una de las funciones que casi nadie usa, o algo que se guardó, sin nombrarlo en una
    orden."""
    starts, place = values.names.pieces.starts, first_other(values)
    place = timer(values, program.gets) if place is None and values.names.is_js else place
    if place is not None:
        return place
    first: Optional[int] = None
    options: Set[str] = set()
    for at, value in options_of_node(values):
        if not values.knows(value, "env"):
            return starts[at]
        first = starts[at] if first is None else first
        options |= values.texts_of(value)
    if options and program.saves:  # carga algo que se guardó aquí
        if sum(map(len, options)) > MAX_OPTIONS:
            return first
        files = {as_variable(path): one for path, one in _saved_at(program, first, values, moves).items()}
        orders = "\n".join(f'NODE_OPTIONS="{text}" node a.js' for text in sorted(options))
        commands = Commands(orders, saved=files, work=program.work)
        if commands.runs_saved or commands.dangers:
            return first
    modules = list(imported_in(values)) if program.saves else []
    saved = {path.rpartition("/")[2] for path in (_saved_at(program, starts[modules[0][0]], values, moves) if modules else ())}
    return next((starts[at] for at, name in modules if f"{name}.py" in saved), None)


def _fetches(code: str, texts: Texts, run: Place) -> Optional[bool]:
    """Si es una orden que descarga algo: execSync("curl https://a"). Lo que da es lo que se descargó. None si no se pudo
    leer."""
    try:
        if run.kind == "tagged":
            return _is_tag(code, run) and bool(FETCHES.search(tagged(code, run.end)))
        return run.kind == "command" and any(FETCHES.search(command) for command in texts.commands(run.end))
    except TooMuchWork:
        return None


IS_TAG = re.compile(r"(?:\A|[=(,;:?&|>!\[{]|[}\n)]\s{0,20}\n|^|\b(?:await|return|yield|of|in|void))\s{0,30}\Z", re.M)
HAS_NAME = re.compile(r"(?:[^`$\\]|\\.|\$(?!\{)){0,2000}\$\{", re.S)
NOT_AN_ORDER = re.compile(r"subprocess\.(?!run\b|call\b|check_|Popen\b|get)")  # subprocess.CalledProcessError(…)


def _is_tag(code: str, run: Place) -> bool:
    """`^${a}$` termina igual que empieza $`ls`, y lo que sigue es código."""
    return bool(IS_TAG.search(code, max(0, run.start - 40), run.start) or HAS_NAME.match(code, run.end + 1))


def _is_told(values: Orders, run: Place) -> bool:
    """Si se sabe qué corre ahí. En un archivo que descarga algo, lo que no se sabe se dice siempre."""
    if run.kind == "tagged":
        return not _is_tag(values.code, run) or values.is_told(run.end, kind="tagged")
    if run.kind == "command":
        return bool(NOT_AN_ORDER.match(values.code, run.start)) or values.is_command_told(run.end)
    return values.is_told(run.end, kind="code")


class Known(NamedTuple):
    """Lo que se sabe de todo el archivo."""
    is_hidden: bool  # si esconde una dirección
    downloads: bool
    runs_alone: bool
    is_hash: bool


def _first_run(program: Program, texts: Texts, runs: List[Place], known: Known, counts: Callable[[int], bool],
               values: Optional[Orders] = None) -> Tuple[str, int]:
    program.harmless.clear()  # lo de antes no contaba con lo que se guarda aquí
    saved, loads = _saved_in(program, texts, counts, values)
    if loads is not None:
        return "runs_download", loads
    moves = [one.end() for one in _some(MOVES, program.code, counts)] if values else []
    program.is_whole = program.is_whole and len(moves) <= MAX_USES
    moves = moves[:MAX_USES]
    maybe: Optional[int] = None
    is_unknown = False  # si no se sabe qué orden corre
    for run in runs:
        try:
            found = _look_at(program, texts, run, known, saved)
            if not found and values and _runs_by_path(program, run, values, moves):
                found = "may_run_download"
        except TooMuchWork:  # los demás se miran igual
            program.is_whole = False
            continue
        if found == "runs_download":
            return found, run.start
        is_unknown = is_unknown or found == "unknown"
        maybe = run.start if maybe is None and found == "may_run_download" else maybe
    try:
        written = _written(program.code, program.work) if is_unknown else None
    except TooMuchWork:
        written, program.is_whole = None, False
    if written is not None:
        return "runs_download", written
    maybe = program.doubt if maybe is None else maybe
    maybe = _run_together(program, runs, values, moves) if maybe is None and values else maybe
    return ("", 0) if maybe is None else ("may_run_download", maybe)


def _saved_at(program: Program, near: int, values: Orders, moves: List[int]) -> Dict[str, Source]:
    """Los archivos donde se guardó una descarga, con las rutas que pueden tener: también si después se los cambió de lugar."""
    saves = frozenset(span for span, place in program.saves.items() if span[1] - span[0] > 2 or abs(place - near) <= SHORT)
    if saves not in program.saved:
        paths = values.moved({path for span in sorted(saves) for path in values.paths(*span)}, moves) if saves else set()
        program.work(NOTE * len(paths))
        more = [ANY_FILE] if THE_FILE in paths or program.saves_any else []  # si son demasiadas, puede ser cualquiera
        program.saved[saves] = dict.fromkeys((THE_FILE, *more, *paths), Source("saved", near, "")) if paths or more else {}
    return program.saved[saves]


def _runs_by_path(program: Program, run: Place, values: Orders, moves: List[int]) -> bool:
    """Si corre por su ruta un archivo donde se guardó una descarga: execFile(file), exec("./a --b")"""
    files = _saved_at(program, run.start, values, moves)
    if not files or run.kind != "command" and not (run.kind == "tagged" and _is_tag(program.code, run)):
        return False
    for order in values.orders(run.end, files, run.kind == "tagged"):
        program.work(NOTE * len(files))
        commands = Commands(order, saved=files, work=program.work)
        if commands.runs_saved or commands.dangers:
            return True
    return False


def _run_together(program: Program, runs: List[Place], values: Orders, moves: List[int]) -> Optional[int]:
    """Dónde hay una orden que descarga algo que corre otra del mismo archivo. Se leen como si fueran un solo script, dos veces:
    la que corre puede estar escrita antes."""
    values.is_cut = False
    orders = list(islice((
        (run.start, order) for run in runs if run.kind == "command" or run.kind == "tagged" and _is_tag(program.code, run)
        for order in values.scripts(run.end, run.kind == "tagged")), MAX_USES))
    values.is_cut = values.is_cut or len(orders) == MAX_USES
    pattern = BRINGS_OR_MOVES if program.saves else DOWNLOADS
    place = next((start for start, order in orders if pattern.search(order)), None)
    if place is None:
        return None
    orders += values.moves_as_orders(moves)
    if values.is_cut and any(MAY_RUN_A_FILE.search(order) for _, order in orders):  # no se ve cada una
        return place
    script = "".join(f"(\n{order}\n)\n" for _, order in orders) * 2
    program.work(len(script))
    files = {as_variable(path): one for path, one in _saved_at(program, place, values, moves).items()}
    commands = Commands(script, saved=files, work=program.work)
    return place if commands.dangers or commands.runs_saved or commands.doubts else None


def _look_at(program: Program, texts: Texts, run: Place, known: Known, saved: Dict[str, Source]) -> str:
    """Si lo que se ejecuta ahí se descargó, con el código que corresponde, o si es una orden que no se sabe cuál es."""
    here = program.at(run.start)
    argument = program.argument(run.end) if run.kind != "tagged" else ""
    if run.kind not in ("code", "renamed"):
        if _is_command_of(program, argument, run, texts, saved):
            return "runs_download"
        return "unknown" if known.runs_alone and run.kind == "command" and program.is_unknown(argument) else ""
    _ask_file(program, argument, "python" if known.is_hash else "node")
    called = program.code[run.start:run.end]
    required = WITH_REQUIRE.match(argument) if "Function" in called else None
    if required and known.downloads and program.is_unknown(required[2]):
        return "runs_download"
    if _is_code_of(argument, run.start, here, known.is_hidden, run.end):
        is_code = here.has_get(run.end, run.end + len(argument)) or _is_code_of(
            _without_texts(AS_FUNCTION.sub("function a", argument)), run.start, here, known.is_hidden)
        return "runs_download" if is_code and (required or known.is_hidden or not program.is_page(here)) else "may_run_download"
    # El de Ruby casi siempre recibe un bloque
    if run.kind != "code" or not required and (not known.downloads or "_eval" in called):
        return ""
    return "may_run_download" if program.is_unknown(required[2] if required else argument) else ""


def danger_in(commands: Commands, has_dangers: bool = True) -> Optional[int]:
    """Dónde lo que corre solo ejecuta lo que descarga, o lo que estaba escondido. Un programa escrito en la orden no tiene por
    qué descargar nada. Sin `has_dangers`, solo cuentan esos programas."""
    places = [one.place for one in commands.dangers] if has_dangers else []
    places += [one.place for one in (*_running_in(commands), *(one for one in commands.programs if GETS.search(one.text)))]
    return min(places, default=None)


def doubts_in(commands: Commands, bare: str = "") -> Dict[str, int]:
    """Dónde parece que ejecuta lo que descarga, y no se sabe. `bare` es como el de `runs_download`."""
    places = [place for place in commands.doubts if (not bare or bare[place] != "_") and not any(
        one.place <= place <= one.place + len(one.text) + 1 for one in _running_in(commands))]  # de esos ya se dice algo
    return {"may_run_download": min(places)} if places else {}


def _names_in(text: str) -> Set[str]:
    return {found[1] or found[2] for found in VARIABLE.finditer(text)}


def in_script(commands: Commands, bare: str = "", environment: Container[str] = ()) -> Dict[str, int]:
    """Todo eso en un script que nada corre, con su código. Ahí es normal descargar y ejecutar, así se instalan miles de
    herramientas, y no lo es esconder de dónde. `environment` son las variables que tienen una dirección en un .env y, con «//»
    adelante, las que solo pueden ser un servidor."""
    places = doubts_in(commands, bare)
    for one in commands.dangers:
        text = commands.as_run(one.text)
        names = _names_in(text) - {*commands.names, *commands.values}
        servers = {"//" + name for server in SERVER.findall(text) for name in _names_in(server) & names}
        is_hidden = one.kind != "download" or not IN_SIGHT.search(text) and any(name in environment for name in names | servers)
        code = "runs_download" if is_hidden else "script_download"
        places[code] = min(one.place, places.get(code, one.place))
    program = next(iter(_running_in(commands)), None)
    if program:
        places["runs_download"] = min(program.place, places.get("runs_download", program.place))
    return places
