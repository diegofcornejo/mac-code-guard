"""Si lo que ejecuta un programa está escrito en ese archivo, o sale de la Mac de la persona.

Se pregunta solo en un archivo que descarga algo, y al revés que en el resto. Aquí no se busca cómo llega lo descargado, porque
hay demasiadas formas de llevarlo: un valor se sabe solo si todo lo que tiene está en estas listas, y también todo lo que recibe
cada uno de sus nombres. Las listas son cortas a propósito. Lo que no está en ellas no se salta: se dice.

Una función contesta de una de dos maneras. Las que se llaman «_is_…» y «_are_…», sí o no. Las que leen algo, con lo que
leyeron, y con NOT_KNOWN si no se sabe: unas devuelven los valores que todavía hay que saber, y otras el lugar por donde se
sigue. `_needs` elige por dónde empezar, `_read` y `_group` leen lo que puede tener un valor, y `_is_kept` mira dónde aparece un
nombre. Esto es lo que entienden. Las pruebas leen esta lista, y cada ejemplo tiene que seguir siendo de su título.

Se sabe, si se sabe «a»
    js  'x' + a · `x ${a}` · [a, ...a] · { b: a, ...a } · c ? a : 'x' · a || 'x' · !a · a as string · () => a
    js  a.b · a[0] · a.trim() · a.split(',') · path.join(a, 'x') · String(a) · require.resolve(a) · Object.assign({}, a)
    js  f()
    py  'x' + a · f'x {a}' · 'x %s' % a · 'x {}'.format(a) · [a, *a] · {'b': a, **a} · a if c else 'x' · a or 'x' · not a
    py  a.b · a[0] · a.strip() · a.split() · os.path.join(a, 'x') · str(a) · Path(a) / 'x' · f()
Se sabe siempre
    js  'x' · 1 · /x/ · process.platform · process.argv[0] · __dirname · os.tmpdir() · import.meta.url · new Date()
    js  fs.readFileSync('x.txt', 'utf8')
    py  'x' · 'x' 'y' · 1 · sys.executable · open('x.txt').read() · Path('x.txt').read_text()
Se sabe en "option", que es lo que recibe un programa que no corre lo que le dan
    js  execSync('git rev-parse HEAD')
    py  subprocess.check_output(['git', 'rev-parse', 'HEAD'])
Se sabe en "env", que son las variables que recibe
    js  process.env.A · { ...process.env, A: a }
    py  os.environ['A'] · os.environ.get('A', a)
NOT_KNOWN, aunque se sepa «a»
    js  h(a) · a.h() · a[c](a) · new f() · h`x` · execSync('git rev-parse HEAD') · process.env.A
    py  h(a) · a.h() · a[c](a) · [b for b in a] · lambda: a · os.environ['A']
Donde aparece «a», que es una lista, solo se mira
    js  a.b · a[0] · a.map(b) · a.join(' ') · if (a) c() · !a · a === b · typeof a · `${a}` · [...a] · 'x' + a
    js  for (const c of a) b · console.log(a) · path.join(a, 'b') · fs.writeFileSync('x', a) · spawn('x', a)
    js  spawn('x', b, { env: a }) · function h(c) { spawn('x', c) } h(a)
    py  a.b · a[0] · ' '.join(a) · not a · a is None · a == b · f'{a}' · [*a] · a + ['b'] · for c in a: b · print(a)
    py  len(a) · subprocess.run(a)
Donde aparece «a», alguien la puede cambiar: ya no se sabe qué tiene
    js  b = a · b(a) · [a] · { a } · a.b() · a.map((x, y, z) => 1) · a.sort()[0] = b · new b(a)
    py  b = a · b(a) · [a] · a.b()
"""
import os
import re
import sys
from array import array
from bisect import bisect_left, bisect_right
from itertools import chain
from typing import Callable, Dict, Iterator, List, NamedTuple, Optional, Set, Tuple

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE]

from commands import LANGUAGES, SHELLS  # noqa: E402
from given import (  # noqa: E402
    ADDS, CALLS_THEM, CHANGES, CHOOSES, EQUALS, GLOBALS, NOT_KNOWN, OF_NODE, PLACES, Given, Names, Part, TooMany, Uses)
from pieces import LINE, MARK, NAME, NUMBER, PATTERN, PIECE, TEXT, Pieces  # noqa: E402

MAX_VALUES = 2000  # que se miran por cada orden
WHOLE = ("code", "option", "env")  # de estos importa todo, y no solo el programa
MAX_DEPTH = 20  # veces que, para saber una orden, hay que saber otra
FALSE = {"false", "False"}
SAYS_WHAT_RUNS = ("shell", "executable", "execPath", "execArgv")  # las opciones de una orden que también lo dicen
RECEIVES = ("input", "stdin", "stdio", "env")  # y las que dicen qué recibe. Solo importan si puede ser una Terminal
OWN_INPUT = {"None", "PIPE", "DEVNULL", "stdin"}
ENVIRONMENT = ("process.env", "os.environ", "os.getenv")  # las variables que ya tiene este programa, y les da a los demás
PUTS = frozenset("update setdefault __setitem__".split())  # y lo que les agrega otra
FEEDS = frozenset("write end writelines".split())
# Lo que se le puede pedir a «stdin» sin darle nada
NOT_FED = frozenset(
    "close destroy on once off addListener removeListener removeAllListeners flush cork uncork drain wait_closed write_eof "
    "unref ref isatty is_closing setDefaultEncoding destroyed writable writableEnded writableLength writableNeedDrain "
    "closed isTTY".split())
STEP = 20  # lo que cuesta mirar un valor más
UNKNOWN = "\ue001"

# --- Lo que se sabe ---
JS_VALUES = frozenset(
    "process.execPath process.execArgv process.platform process.arch process.argv0 process.pid process.version "
    "process.versions path.sep path.delimiter os.EOL __dirname __filename undefined NaN Infinity "
    "Number.MAX_SAFE_INTEGER".split())
PY_VALUES = frozenset(
    "sys.executable sys.platform sys.prefix sys.base_prefix sys.version_info sys.maxsize os.sep os.linesep os.pathsep os.name "
    "os.curdir __file__ __name__ subprocess.PIPE subprocess.STDOUT subprocess.DEVNULL".split())
JS_LISTS = frozenset(
    "Object.keys Object.values Object.entries Object.fromEntries Object.freeze Array.from Array.of Set Map".split())
JS_FUNCTIONS = JS_LISTS | frozenset(
    "path.join path.resolve path.dirname path.basename path.normalize path.relative path.extname os.tmpdir os.homedir "
    "os.platform os.arch os.type os.release process.cwd String Number Boolean parseInt parseFloat JSON.stringify JSON.parse "
    "Math.max Math.min Math.floor Math.round Math.ceil Math.random Date Date.now RegExp Array.isArray encodeURIComponent "
    "url.fileURLToPath url.pathToFileURL url.URL URL require.resolve fs.realpathSync fs.existsSync fs.mkdtempSync "
    "fs.promises.mkdtemp crypto.randomUUID util.format".split())
PY_LISTS = frozenset("list tuple dict set sorted reversed enumerate zip range map filter shlex.split".split())
PY_FUNCTIONS = PY_LISTS | frozenset(
    "os.path.join os.path.dirname os.path.basename os.path.abspath os.path.realpath os.path.normpath os.path.relpath "
    "os.path.expanduser os.path.exists os.path.isfile os.path.isdir os.getcwd os.fspath os.getpid str int float bool len repr "
    "min max sum any all shutil.which shlex.quote shlex.join tempfile.mkdtemp tempfile.mkstemp tempfile.gettempdir "
    "tempfile.TemporaryDirectory tempfile.NamedTemporaryFile platform.system platform.machine platform.release pathlib.Path "
    "pathlib.PurePath pathlib.Path.cwd pathlib.Path.home time.time time.strftime datetime.datetime.now datetime.date.today "
    "datetime.datetime.today datetime.datetime.utcnow compile".split())
# Lo que se le puede pedir a un valor que se sabe, y solo da algo que ya tenía
TO_LISTS = frozenset(
    "split rsplit splitlines partition rpartition filter map flat flatMap keys values entries items copy".split())
SAME = frozenset("slice concat reverse sort at pop shift find findLast get replace".split())  # una lista, o un texto
STILL_MANY = frozenset("slice concat reverse sort".split())  # de una lista, dan otra
TO_TEXT = frozenset(
    "join trim trimStart trimEnd replaceAll toString toLowerCase toUpperCase padStart padEnd substring substr charAt includes "
    "startsWith endsWith indexOf lastIndexOf some every findIndex toFixed toISOString getTime localeCompare normalize repeat "
    "has test strip lstrip rstrip format lower upper title startswith endswith encode decode zfill ljust rjust as_posix "
    "resolve absolute joinpath with_suffix with_name relative_to expanduser exists is_file is_dir index count removeprefix "
    "removesuffix strftime isoformat hasOwnProperty".split())
METHODS = TO_LISTS | SAME | TO_TEXT
OWNERS = frozenset(  # lo que tiene algo de eso: "path", y "os.path"
    one.rsplit(".", size)[0] for one in JS_VALUES | JS_FUNCTIONS | PY_VALUES | PY_FUNCTIONS
    for size in range(1, one.count(".") + 1))
ALL_NAMES = (  # lo que da todos los nombres de un programa de Python
    "globals locals builtins __builtins__ __dict__ _getframe currentframe f_globals f_locals __globals__ __main__".split())
JS_ALLOWED = frozenset("new typeof void await in instanceof of true false null".split())
PY_ALLOWED = frozenset("not and or is in if else for await None True False".split())
OF_IMPORT = frozenset("url dirname filename dir path".split())  # import.meta.url
SHOWS = frozenset("log info warn error debug print write stringify String str len isArray join".split())  # no cambian eso
RUNS = re.compile(  # corren una orden, y no cambian la lista que reciben
    r"(?:exec|spawn)(?:File)?(?:a|Sync|aSync|Async|P|Promise)?|fork|run|call|check_call|check_output|Popen")
CHANGES_ITS_OWN = frozenset("read readSync readv readvSync".split())  # de lo de Node, lo que cambia algo que recibe

# Leer un archivo del repositorio, si nada de lo que hay en este puede haber guardado uno
READS = frozenset("read readline readlines read_text read_bytes".split())
READERS = frozenset("open fs.readFileSync fs.promises.readFile".split())
SAVES = re.compile(
    r"[wW]rit|[pP]ipe|[sS]ave|[dD]ump|[cC]op[yi]|\bcp\b|[mM]ove|[rR]ename|[lL]ink|[dD]ownload|[rR]etrieve|[eE]xtract|[zZ]ip"
    r"|\btar\b|curl|wget|clone|[iI]nstall|[\"'](?:[wax]b?\+?|r\+b?|rb\+)[\"']|\bmode\b|\bflag|\bopenSync|Bun\."
    r"|>>?\s{0,9}[\w./$~{\"']+[\"'`]")
ELSEWHERE = re.compile(r"[rbuRBUf]{0,2}[\"'`]?(?:[/~]|\.\./)|.*(?:tmp|temp|home|user)", re.S | re.I)

THIS_ONE = ("process.execPath", "process.argv0", "sys.executable")  # Node o Python
WITH_THE_NAME = ("path.join", "path.resolve", "os.path.join", "path.normalize")  # lo último que reciben
PATHS = frozenset(  # y lo que da siempre una ruta entera
    "__filename __file__ url.fileURLToPath path.resolve require.resolve os.path.abspath os.path.realpath".split())
NOTHING = frozenset("null undefined None true false True False".split())
FORMATS = re.compile(r"%[-+ #\d.]{0,9}(?:\(\w{1,60}\))?[a-zA-Z]")
FIELDS = re.compile(r"\{[^{}]{0,60}\}")
LEADS = (  # dónde va el nombre de un programa, o un programa
    r"(?:\A|[;&|\n(`]|(?<![\w-])(?:then|do|else|sudo|exec|eval|xargs|env|nohup|time|command)(?=\s)"
    r"|(?<![\w-])(?:(?:ba|z|da|k)?sh|node|bun|deno|python[\d.]{0,4}|perl|ruby|php|osascript)\s(?:[^;&|\n]{0,200}\s)?"
    r"(?:-\w{0,3}[cep]|--eval|--print|eval)(?=[\s=]))[\s=]{0,9}[\"'\\]{0,3}")
LEADS_UNKNOWN = re.compile(f"{LEADS}(?={UNKNOWN})")
LEADS_ANY = re.compile(f"{LEADS}{UNKNOWN}(?=[\\s;&|)\"'`]|\\Z)")  # y nada más: "${a} -s", y no "${a}/tsc"
LEADS_NAME = re.compile(rf"{LEADS}\$\{{?(\w+)")  # sh -c "$A"
TAKES_ONE = re.compile(  # -o pipefail, y --import a
    r"-\w{0,9}[oOWXFvrC]|--(?:require|import|(?:experimental-)?loader|input-type|conditions)")
A_LANGUAGE = re.compile(r"(?:java|apple)script", re.I)  # osascript -l JavaScript
FIND, RUNS_EACH = re.compile(rf"(?:.*[/{UNKNOWN}])?g?find", re.S), frozenset("-exec -execdir -ok -okdir".split())
IS_PROGRAM = re.compile(r"-\w{0,3}[cep]|--(?:eval|print|command)")
PROGRAMS = "|".join(sorted(SHELLS | LANGUAGES.keys()))
INTERPRETER = re.compile(  # y los que bajan el paquete que se les pide, y lo corren. Si el final no se ve, puede ser uno
    rf"(?:.*[/\\{UNKNOWN}])?(?:{PROGRAMS}|[gmn]?awk|npx|bunx|pnpx|uvx|)[\d.]{{0,9}}(?:\.exe|\.cmd)?|.*{UNKNOWN}", re.S | re.I)
A_TERMINAL = re.compile(rf"(?:.*/)?(?:{PROGRAMS}|ssh)[\d.]{{0,9}}(?:\.exe|\.cmd)?", re.S | re.I)  # una palabra que lo es
BETWEEN = re.compile(r"[\s;&|()<>`\"'$={}\\]+")  # lo que separa las palabras de una orden
PASSES = re.compile(  # corren lo que se les da
    rf"(?:.*[/{UNKNOWN}])?(?:env|sudo|doas|xargs|nohup|nice|timeout|open|caffeinate|arch|time)", re.S)
INSTALLER = re.compile(rf"(?:.*[/{UNKNOWN}])?(?:npm|pnpm|yarn|bun|pip[\d.]{{0,4}})(?:\.cmd)?", re.S)  # y estos, lo que instalan
INSTALLS = frozenset("i install add".split())
RUNS_ONE = frozenset("exec x dlx".split())  # y esto, lo primero que sigue
MANY = re.compile(r"[|;&<>\n]|\$\(|`")  # una orden que tiene otras, o que guarda algo
# Lo que git cuenta de este mismo repositorio, si el archivo no trae otro
OF_GIT = re.compile(
    r"git (?:log|describe|rev-parse|rev-list|branch|tag|merge-base|show|status|diff|config)(?: [^$`;|&<>\\\n]{0,300})?")
OF_ORDER = ("child_process.execSync", "execSync", "subprocess.check_output")
BRINGS_ANOTHER = re.compile(r"\bgit\b.{0,40}\b(?:clone|submodule|checkout|worktree|init)\b|\bdegit\b|\btiged\b")
WRITTEN = re.compile(r"\s*(?:\"[^\"\\\n]*\"|'[^'\\\n]*'|`[^`\\$]*`)\s*[,)]")


class Value(NamedTuple):
    """Un valor, y qué hay que saber de él."""
    start: int
    end: int
    # "order": qué corre. De una lista, el programa y no sus opciones; de un texto, todo: a una Terminal le puede dar otra
    # orden. "shell": lo mismo, y la lista también se vuelve un texto. "each": de cada cosa de una lista. "code": todo.
    # "option": todo, y se cree lo que cuenta git. "env": todo, y se creen las variables que ya había. "args": lo que recibe
    # una Terminal o Node. "more": lo que se le agrega a una orden, que en una lista es una opción
    kind: str = "order"


class Values:
    def __init__(self, code: str, language: str = "js", is_hash: bool = False,
                 whole: Optional[Tuple[str, Callable[[int], int]]] = None) -> None:
        """`language` es "js", "ts" o "py". Vacío si es otro: ahí solo se sabe lo que está escrito. Si a `code` se le quitó
        algo, `whole` es el que lo tiene todo, y cómo ir de un lugar de ese al de `code`: en Python importan los espacios del
        comienzo de cada línea, y lo que parece un comentario puede estar en un texto."""
        self.whole = whole
        self.code, self.language, self.is_hash = code, language, is_hash
        self.found: Optional[Names] = None
        self.left = 3_000_000
        self.is_odd = False  # si no se pudo separar bien, y de los nombres no se sabe nada
        self.is_open = self.is_patched = self.has_another = False
        self.changed: Set[str] = set()  # lo de Node o de Python que alguien puede haber cambiado
        self.can_read = not SAVES.search(code)  # si un archivo que lee es del repositorio
        self.touched: Set[str] = set()  # los nombres que hay en un texto que se ejecuta como código
        self.known: Dict[str, Optional[List[Given]]] = {}
        self.told: Set[Value] = set()
        self.programs: Dict[str, Optional[Set[str]]] = {}  # los que puede ser cada nombre
        self.scalar: Dict[str, bool] = {}
        self.splits: Dict[str, bool] = {}
        self.kept: Dict[str, bool] = {}
        self.named: Dict[str, bool] = {}  # si un texto nombra una Terminal
        self.is_fed: Optional[bool] = None  # si se sabe lo que se le escribe a un programa que ya está corriendo
        self.is_set: Optional[bool] = None  # y lo que se pone en las variables que todos reciben
        self.depth = 0

    @property
    def names(self) -> Names:
        """El código, separado. Tarda, y casi ningún archivo lo necesita."""
        if self.found is None:
            pieces = Pieces(self.whole[0] if self.whole else self.code, self.language or ("py" if self.is_hash else "js"))
            self.starts = pieces.starts
            if self.whole:
                pieces.starts, pieces.ends = (array("l", map(self.whole[1], one)) for one in (pieces.starts, pieces.ends))
            names = Names(pieces)
            self.is_odd = pieces.is_odd or not self.language
            self.has_another = bool(BRINGS_ANOTHER.search(self.code))
            self.changed = self._look_for_changed(names)
            self.found = names
            self._look_outside(names)
        return self.found

    def _look_outside(self, names: Names) -> None:
        """Si el archivo puede cambiar un nombre sin decir cuál, o lo que hace un texto cualquiera cuando se le pide algo."""
        words = names.words
        if names.is_js:
            self.is_open = any(
                words[at + 1] not in (".", "?.") and words[at - 1] not in (".", "?.", "typeof") and not names.uses(
                    one).is_declared for one in GLOBALS for at in names.places.get(one, ())) or self._is_this_open(names)
            self.is_odd = self.is_odd or any(
                words[at + 1] == "(" and words[at - 1] != "." for at in names.places.get("with", ()))
            self.is_patched = bool({"__proto__", "prototype"} & names.asked) or any(
                names.places.get(one) for one in ("__proto__", "setPrototypeOf")) or any(
                    words[at + 1] != "." and not self._is_compared(at, at + 1) for at in names.places.get("prototype", ())
                    if not names.is_own(words[at - 2])) or any(
                        not self._is_compared(at, names.after(at + 1)) for at in names.places.get("getPrototypeOf", ()))
        else:
            self.is_open = "__main__" in names.asked or any(map(names.places.get, ALL_NAMES)) or any(
                words[at + 1:at + 3] == ["(", ")"] for at in names.places.get("vars", ())) or any(
                    words[at + 1] == "[" and words[at + 2] == "__name__" or words[at + 1] == "." and (
                        words[at + 3:at + 5] == ["(", "__name__"]) for at in names.places.get("modules", ()))

    def _is_this_open(self, names: Names) -> bool:
        """Si con «this» se puede cambiar un nombre que nadie declaró: this[a] = b, y c(this). En una clase nunca es eso."""
        words, last = names.words, -1
        classes = names.places.get("class", [])
        for at in names.places.get("this", ()):
            if words[at + 1] in (".", "?.", ":") or words[at - 1] in (".", "?.", "typeof") or self._is_compared(at, at + 1) or (
                    words[at - 1] == "(" and words[at - 2] in ("call", "apply", "bind")):  # la que lo recibe también es de aquí
                continue
            for start in classes[bisect_left(classes, last):bisect_left(classes, at)] if at > last else ():
                body = next((one for one in names.level(start + 1, at) if words[one] == "{"), -1)
                last = max(last, names.mates[body] if body >= 0 else -1)
            if at > last:
                return True
        return False

    def _look_for_changed(self, names: Names) -> Set[str]:
        """Lo de Node o de Python que se le da a alguien que puede cambiarlo: Object.assign(require("path"), a)."""
        words, changed = names.words, set()
        waiting = [(at, names.after(at + 1), found[1]) for word in ("require", "import") if names.is_js
                   for at in names.places.get(word, ()) if words[at + 1] == "("
                   for found in [OF_NODE.fullmatch(words[at + 2].strip("\"'`"))] if found]
        seen: Set[Tuple[str, str]] = set()

        def follow(at: int, what: str) -> None:
            if (words[at], what) not in seen:
                if len(seen) >= MAX_VALUES:
                    raise TooMany
                seen.add((words[at], what))
                names.spend(len(names.places[words[at]]))
                waiting.extend((one, one + 1, what) for one in names.places[words[at]] if one != at and not (
                    one in names.imported or words[one - 1] in (".", "?.") or names.is_js and names.is_key(one)))
        for at, one in names.imported.items():
            if one.name in OWNERS:
                follow(at, one.name)
        for start, end, what in waiting:  # crece mientras se recorre
            while words[end] == "." and f"{what}.{words[end + 1]}" in OWNERS:
                what, end = f"{what}.{words[end + 1]}", end + 2
            if words[end] in (".", "?.", "(", "=") or words[start - 1] in ("typeof", "from", "import", "del") or (
                    end == start + 1 and names.is_only_seen(start)):
                continue
            before = start - (words[start - 1] == "await") - 1
            if words[before] == "=" and names.kinds[before - 1] == NAME and words[before - 2] not in (".", "?."):
                follow(before - 1, what)
            elif words[before] != "=" or words[before - 1] != "}":
                changed.add(what)
        return changed

    def _is_compared(self, at: int, after: int) -> bool:
        """Si de Object.getPrototypeOf(a) y de Object.prototype solo se mira si son los mismos."""
        words, group = self.names.words, self.names.inside[at]
        return words[after] in EQUALS or words[at - 3] in EQUALS or words[after] in (",", ")") and group >= 0 and (
            words[group] == "(" and words[group - 1] in ("strictEqual", "equal", "is", "create"))

    # --- Lo que se pregunta ---

    def knows(self, part: Part, kind: str = "code") -> bool:
        """Si se sabe todo lo que hay ahí."""
        return self._is_known(Value(*part, kind))

    def written_in(self, part: Part) -> Optional[str]:
        """El texto que se arma ahí, con una marca en lo que no está escrito. None si no es un texto."""
        joined = self._joined(*self._bare(*part))
        return joined[0] if joined else None

    def is_content_told(self, place: int, index: int) -> bool:
        """Si se sabe lo que guarda la función que empieza ahí: fs.writeFile("a", b)."""
        parts = self._received(place) or []
        return len(parts) > index and self._is_known(Value(*parts[index], "code"))

    def is_told(self, place: int, kind: str) -> bool:
        """Si se sabe lo que recibe la función que empieza ahí, o el texto de $`…`."""
        if kind == "tagged":
            at = bisect_left(self.names.pieces.starts, place)
            if not self.names.opens(at) or not self._is_known(Value(at, self.names.mates[at] + 1, kind)):
                return False
            order, tag = (at, self.names.mates[at] + 1), self.names.mates[at - 1]
            orders = self._programs(*order) or set()  # $`a`.pipe($`sh`)
            if self._waits({one for one in orders if UNKNOWN not in one}, []):
                return False
            given = self.names.parts(tag) if 0 <= tag < at - 1 and self.names.words[tag] == "(" else []  # $({ input: a })`sh`
            return not self._has_terminal([order]) or self._is_received_told(given)
        if WRITTEN.match(self.code, place) and "=" not in self.code[place:place + 9999].partition(")")[0]:
            return True
        parts = self._received(place)
        if parts is None:
            return bool(WRITTEN.match(self.code, place))
        group = bisect_left(self.names.pieces.ends, place)
        is_function = {"Function", "constructor"} & set(self.names.words[max(0, group - 3):group])  # Function("a", b)
        return all(self._is_known(Value(*one, kind)) for one in (parts if is_function else parts[:1]))

    def is_command_told(self, place: int) -> bool:
        """Lo mismo, con todo lo que recibe una función que ejecuta una orden: exec(a), spawn("sh", ["-c", a])."""
        parts = self._received(place)
        if parts is None:
            return bool(WRITTEN.match(self.code, place))
        group = bisect_left(self.names.pieces.ends, place)
        is_shell = self.names.is_js and self.names.words[group - 1] in ("exec", "execSync")
        return self._is_run_told(parts, "shell" if is_shell and len(parts) < 2 else "order") and self.left > 0

    def are_options_told(self, place: int) -> bool:
        """Si se saben las opciones que dicen qué corre: fork("a.js", { execArgv: ["-e", a] })."""
        parts = self._received(place)
        return parts is None or self._are_options_told(parts)

    def _are_options_told(self, parts: List[Part]) -> bool:
        return all(self._is_known(one) for name in SAYS_WHAT_RUNS for one in self._given_as(parts[1:], name))

    def is_settled(self) -> bool:
        """Si no se encontró otro texto que se ejecuta como código. Si se encontró, lo que se sabía de sus nombres no vale."""
        found = {name for name in self.touched if self.known.get(name)}
        self.known = {name: NOT_KNOWN for name in self.touched}
        self.programs.clear()
        self.told.clear()
        self.is_fed = self.is_set = None
        return not found

    def _received(self, place: int) -> Optional[List[Part]]:
        """Lo que recibe la función que se llama ahí. None si no es código: puede estar en un texto."""
        at = bisect_left(self.names.pieces.ends, place)
        if at >= len(self.names.words) or self.names.pieces.ends[at] != place or not self.names.opens(at):
            return None
        return self.names.parts(at)

    def _is_run_told(self, parts: List[Part], kind: str = "order", depth: int = 0) -> bool:
        if not parts:
            return True
        names, words = self.names, self.names.words
        if words[parts[0][0]] == "{" and names.is_js:  # Bun.spawn({cmd: […]}). Con execa({cwd: a}) todavía no corre nada
            given = [one for one in names.parts(parts[0][0]) if words[one[0]].strip("\"'") == "cmd"]
            return all(self._is_run_told([(start + 2 if words[start + 1] == ":" else start, end), parts[0]], kind, depth + 1)
                       for start, end in given if words[start + 2] != "{")
        calls = self._calls_with(parts) if depth < MAX_DEPTH else None
        if calls:
            return all(self._is_run_told(one, kind, depth + 1) for one in calls)
        if not self._is_known(Value(*parts[0], kind)) or not self._are_options_told(parts):
            return False
        programs = self._programs(*parts[0])
        rest = [one for one in parts[1:] if not self._is_setting(one)]
        has_shell = any(words[one.end - 1] not in FALSE for one in self._given_as(parts[1:], "shell"))
        items = self._items(rest[0]) if rest else []
        if rest and has_shell and not self._is_known(Value(*rest[0], "option")) or not self._is_passed_told(
                programs, items or rest[:1], not items):
            return False
        if self._may_be(programs, INTERPRETER) and rest and not self._is_known(Value(*rest[0], "args")):
            return False
        return not self._has_terminal([parts[0], *rest[:1]]) or self._is_received_told(parts[1:])

    def _has_terminal(self, order: List[Part]) -> bool:
        """Si alguna palabra de una orden puede ser una Terminal, o un programa que corre lo que recibe: sudo sh, y a | sh."""
        texts = [self._programs(*order[0]), *(self._programs(*one) for one in chain(
            self._all_items(order[0])[1:], *(self._all_items(one) or [one] for one in order[1:])))]
        first = texts[0]
        if first is NOT_KNOWN or self._may_be(first, PASSES) and any(
                one is NOT_KNOWN or any(UNKNOWN in text for text in one) for one in texts[1:]):
            return True
        return any(self._names_one(text) for one in texts for text in one or ()) or any(map(LEADS_ANY.search, first)) or (
            len(texts) > 1 or len(order) > 1) and self._may_be(first, INTERPRETER)

    def _names_one(self, text: str) -> bool:
        """Si una de las palabras de ese texto es una Terminal, o un programa que corre lo que recibe."""
        if text not in self.named:
            self.named[text] = any(map(A_TERMINAL.fullmatch, BETWEEN.split(text)))
        return self.named[text]

    def _is_received_told(self, parts: List[Part]) -> bool:
        """Si se sabe todo lo que recibe una orden: lo que lee, sus variables, y lo que se le escribe después."""
        words = self.names.words
        others = [] if self.names.is_js else [  # os.execve(a, b, c)
            one for one in parts if words[one[0]] != "**" and words[one[0] + 1] != "="][1:]
        if self.names.is_js:
            for index, part in enumerate(parts):
                start, _ = self._bare(*part)
                if words[start] == "{" or words[part[0]] == "..." or index and not self._is_setting(part):
                    if not self._is_object_seen(*part):
                        return False
        return all(self._is_object_seen(*one) for one in parts if words[one[0]] == "**") and all(
            self._is_known(Value(*one, "env")) for one in others) and all(
                self._is_input_told(parts, name) for name in RECEIVES) and self._is_fed_told() and self._is_environment_told()

    def _waits(self, programs: Optional[Set[str]], items: List[Part]) -> bool:
        """Si es una Terminal, o Node, y no se le dice qué correr: corre lo que le llegue después."""
        told = [self._programs(*one) for one in items]
        if any(one is not NOT_KNOWN and not any(text[:1] == "-" for text in one) for one in told):
            return False
        return programs is NOT_KNOWN or any(
            words and INTERPRETER.fullmatch(words[0]) and all(word[0] == "-" for word in words[1:])
            for words in map(str.split, programs))

    def _is_fed_told(self) -> bool:
        """Si se sabe lo que este archivo le escribe a un programa que ya está corriendo: a.stdin.write(b), a.communicate(b)."""
        if self.is_fed is None:
            names, words = self.names, self.names.words
            calls = [at + 1 for at in names.places.get("communicate", ()) if not names.is_js]
            self.is_fed = all(map(self._is_stream_told, self._places_of(self._streams()))) and all(
                words[at] == "(" and all(self._is_known(Value(*one, "code")) for one in names.parts(at)) for at in calls)
        return self.is_fed

    def _streams(self) -> Iterator[Part]:
        """Dónde está lo que lee un programa que ya está corriendo: a.stdin, a.stdio[0], y { stdin } = a."""
        names, words = self.names, self.names.words
        is_own = names.module("stdin") in ("process.stdin", "sys.stdin")
        for at in names.places.get("stdio", ()):
            if words[at + 1] == "[" and words[at + 2] not in ("1", "2"):
                yield at, names.after(at + 1)
            elif words[at - 1] in (".", "?.") and words[at + 1] not in ("[", "="):
                yield at, at + 1
        for at in names.places.get("stdin", ()):
            if words[at - 1] in (".", "?."):
                if words[at - 2] not in ("process", "sys") and words[at + 1] != "=":
                    yield at, at + 1
            elif not is_own and at not in names.imported and self._is_unpacked(at):
                yield (at + 2, at + 2) if words[at + 1] == ":" else (at, at)

    def _is_unpacked(self, at: int) -> bool:
        """Si ese nombre sale de un objeto: const { a } = b, y ({ a: c }) => …"""
        names, words, group = self.names, self.names.words, self.names.inside[at]
        return names.is_js and group >= 0 and words[group] == "{" and words[at - 1] in ("{", ",") and (
            words[names.mates[group] + 1] == "=" or names.inside[group] >= 0 and bool(names.function_of(names.inside[group])))

    def _places_of(self, waiting: Iterator[Part]) -> Iterator[Part]:
        """Esos lugares, y los de cada nombre que recibe lo que hay en uno: a = b.stdin. Donde se declara va vacío."""
        names, words = self.names, self.names.words
        places, seen = list(waiting), set()
        for start, end in places:  # crece mientras se recorre
            begin = names.start_of(end) if end > start else start
            is_whole = names.chain(end)[0] == end or words[end] == "!" and words[end + 1] not in (".", "[", "?.")
            is_named = end > start and is_whole and words[begin - 1] == "=" and names.kinds[begin - 2] == NAME and (
                words[begin - 3] not in (".", "?."))
            at = begin - 2 if is_named else start
            if is_named or end == start:
                if words[at] not in seen:
                    if len(seen) >= MAX_VALUES:
                        raise TooMany
                    seen.add(words[at])
                    names.spend(len(names.places.get(words[at], ())))
                    places += [(one, one + 1) for one in names.places.get(words[at], ()) if one != at and not (
                        one in names.imported or words[one - 1] in (".", "?.") or names.is_js and names.is_key(one))]
            if end > start:
                yield begin, end

    def _is_stream_told(self, place: Part) -> bool:
        """Si se sabe lo que se escribe ahí."""
        names, words, (start, end) = self.names, self.names.words, place
        end += words[end] == "!"
        if words[end] in (".", "?.") and words[end + 1] == "buffer":
            end += 2
        if words[end] in (".", "?."):
            if words[end + 1] in FEEDS:
                return words[end + 2] == "(" and all(
                    self._is_setting(one) or self._is_known(Value(*one, "code")) for one in names.parts(end + 2))
            return words[end + 1] in NOT_FED
        return words[start - 1] == "=" or words[end] == "=" or self._is_asked(start, end) or self._is_unpacked(start)

    def _is_asked(self, start: int, end: int) -> bool:
        """Si solo se mira si está: if (a), !a, a && b, a is None."""
        words, group = self.names.words, self.names.inside[start]
        return words[start - 1] in ("!", "typeof", "not", "if", "assert", "and", *EQUALS) or words[end] in (
            "&&", "?", "and", *EQUALS) or group >= 0 and words[group] == "(" and words[group - 1] in ("if", "while") and (
                words[start - 1] in ("(", "&&", "||") and words[end] in (")", "||"))

    def _is_environment_told(self) -> bool:
        """Si se sabe todo lo que este archivo pone en las variables que recibe un programa: process.env.A = b."""
        if self.is_set is None:
            names = self.names
            puts = [names.parts(at + 1) for at in names.places.get("putenv", ()) if names.words[at + 1] == "("]
            self.is_set = all(map(self._is_put_told, self._places_of(self._environments()))) and all(
                self._is_known(Value(*one, "env")) for parts in puts for one in parts)
        return self.is_set

    def _environments(self) -> Iterator[Part]:
        """Dónde están esas variables: process.env, os.environ, y { env } = process."""
        names, words = self.names, self.names.words
        word, owner = ("env", "process") if names.is_js else ("environ", "os")
        for at in names.places.get(word, ()):
            if words[at - 1] in (".", "?."):
                if words[at - 2] == owner or names.module_in(names.start_of(at - 1), at - 1) == owner:
                    yield at, at + 1
            elif at in names.imported and names.imported[at].name in ENVIRONMENT:
                yield at, at
            elif self._is_unpacked(at):
                begin = names.mates[names.inside[at]] + 2
                if words[begin] == owner or names.module_in(begin, names.end_of(begin)) == owner:
                    yield (at + 2, at + 2) if words[at + 1] == ":" else (at, at)

    def _is_put_told(self, place: Part) -> bool:
        """Si se sabe lo que se pone ahí, y si nadie más lo recibe."""
        names, words, (start, end) = self.names, self.names.words, place
        after, last = names.chain(end)
        if words[after] == "=" or words[after] in CHANGES or words[after] in CHOOSES:
            return self._is_known(Value(after + 1, names.end_of(after + 1), "env"))
        if after > end:
            return words[after] != "(" or last not in PUTS or all(
                self._is_known(Value(*one, "env")) for one in names.parts(after))
        group = names.inside[start]
        if group < 0 or words[group] != "(" or words[start - 1] not in ("(", ",") or words[end] not in (",", ")") or (
                self._is_asked(start, end)):
            return True  # se copia, se mira, o es una opción: { env: process.env }
        called, parts = words[group - 1], names.parts(group)
        if called == "assign" and parts[0][0] == start:
            return all(self._is_known(Value(*one, "env")) for one in parts[1:])
        return called in SHOWS or names.module_in(names.start_of(group), group) in JS_LISTS | PY_LISTS | {"Object.assign"}

    def _is_setting(self, part: Part) -> bool:
        """spawn("sh", { … }), exec("sh", (a, b) => …), y run("sh", cwd=a, **b)."""
        words, start = self.names.words, part[0]
        return words[start] in ("{", "function", "async", "**") or words[start + 1] == "=>" or words[start] == "(" and bool(
            self.names.function_of(start)) and self.names.is_js or words[start + 1] == "=" and not self.names.is_js or (
                words[start:start + 2] == ["...", "{"])

    def _is_object_seen(self, start: int, end: int, depth: int = 0) -> bool:
        """Si se ve cómo se llama cada cosa que tiene un objeto. Lo que vale cada una no se mira."""
        names, words = self.names, self.names.words
        start, end = self._bare(start, end)
        if start >= end or words[start] in NOTHING and end - start == 1:
            return True
        choices = self._choices(start, end) if depth < MAX_DEPTH else []
        if len(choices) != 1:
            return bool(choices) and all(self._is_object_seen(*one, depth + 1) for one in choices)
        if words[start] == "{" and names.after(start) == end:
            return all(names.kinds[begin] in (NAME, TEXT) or words[begin] in ("...", "**") and self._is_object_seen(
                begin, stop, depth + 1) for begin, stop in names.parts(start))
        uses = names.uses(words[start]) if end - start == 1 and names.kinds[start] == NAME else None
        return uses is not None and uses.is_all and bool(uses.given) and all(
            one.how in ("=", "told", "part") and self._is_object_seen(one.start, one.end, depth + 1) or one.how == "function"
            or one.how == "part" and self._is_key_seen(one.start) or one.how == "placed" and (
                names.kinds[one.start] == TEXT or words[one.start - 1] == ",") for one in uses.given)

    def _is_key_seen(self, start: int) -> bool:
        """Si se ve cuál es la que recibe el valor que empieza ahí: a.b = c, a["b"] = c, y run(b=c)."""
        words, kinds = self.names.words, self.names.kinds
        return words[start - 1] == "=" and (kinds[start - 2] == NAME or words[start - 2] == "]" and kinds[start - 3] == TEXT)

    def _given_as(self, parts: List[Part], name: str) -> Iterator[Value]:
        """Lo que recibe la opción que se llama así: { shell: a }, shell=a. Si no se ven todas las que tiene la orden, también
        cuentan las que se escriben en otro lugar."""
        names, words = self.names, self.names.words
        is_seen = all(words[start] in ("[", "(") or names.kinds[start] == TEXT or self._is_setting((start, end)) and not (
            {"...", "**"} & set(words[start:end])) for start, end in parts)
        places = names.places.get(name, []), names.quoted.get(name, [])
        if is_seen:  # solo las de esta orden: buscarlas en todo el archivo, por cada una, tarda mucho
            places = tuple([at for start, end in parts for at in one[bisect_left(one, start):bisect_left(one, end)]]
                           for one in places)
        names.spend(sum(map(len, places)))
        for place in chain(*places):
            is_here = is_seen or any(start <= place < end for start, end in parts)
            at = place + (words[place - 1] == "[" and words[place + 1] == "]")  # { ["shell"]: a }, y a["shell"] = b
            is_told = words[at - 1] in ("(", ",") or at > place  # run(shell=a), y no «shell = a»
            is_key = at > place or names.is_key(place)  # y no function a(env: string)
            if words[at + 1] == ":" and is_key or words[at + 1] == "=" and (is_here or names.is_js or is_told):
                yield Value(at + 2, names.end_of(at + 2), "code")
            elif is_here and words[at - 1] in ("{", ",") and words[at + 1] in (",", "}"):  # { shell }
                yield Value(at, at + 1, "code")

    def _is_input_told(self, parts: List[Part], name: str) -> bool:
        """Si se sabe lo que va a leer el programa, o si es lo que le llega al de este archivo."""
        names, words = self.names, self.names.words
        for one in self._given_as(parts, name):
            values = [one._replace(kind="env" if name == "env" else "code")]
            if name == "stdio" and words[one.start] == "[" and names.after(one.start) == one.end:  # lo que lee, no lo que dice
                values = [Value(*part, "code") for at, part in enumerate(names.parts(one.start)) if at not in (1, 2)]
            if not all(name in ("stdin", "stdio") and self._is_own_input(value) or self._is_known(value) for value in values):
                return False
        return True

    def _is_own_input(self, value: Value) -> bool:
        """Si es lo que le llega al programa de este archivo, o algo que se le va a escribir después."""
        words, last = self.names.words, value.end - 1
        return words[last] in OWN_INPUT and (words[last] != "stdin" or words[last - 2] in ("sys", "process"))

    def _is_passed_told(self, programs: Optional[Set[str]], items: List[Part], has_more: bool = False) -> bool:
        """Si se sabe lo que recibe «sudo», que lo corre, o «npm install», que lo instala. Con `has_more` no se ve todo."""
        if programs and self._may_be(programs, FIND):  # find . -exec sh -c a ;
            runs = next((at for at, one in enumerate(items) if (self._programs(*one) or set()) & RUNS_EACH), len(items))
            return all(self._is_known(Value(*one, "option")) for one in items[runs + 1:])
        first = self._programs(*items[0]) if items and not has_more and not self._is_many(items[0]) else NOT_KNOWN
        if not self._may_be(programs, PASSES):
            is_other = first is not NOT_KNOWN and not first & (INSTALLS | RUNS_ONE) and not any(UNKNOWN in one for one in first)
            if not items or not self._may_be(programs, INSTALLER) or is_other:
                return True
            if first is not NOT_KNOWN and first <= RUNS_ONE:  # yarn exec a …: las opciones son de «a»
                return self._are_told(items[1:])
        return all(self._is_known(Value(*one, "option")) for one in items)

    def _is_known(self, value: Value) -> bool:
        """Si se sabe un valor, y todo lo que hay que saber para saberlo."""
        self.depth += 1
        waiting, seen = [value], set()
        try:
            for one in waiting:  # crece mientras se recorre
                if one in self.told or one in seen:
                    continue
                seen.add(one)
                self.left -= STEP
                is_too_much = len(seen) > MAX_VALUES or self.left < 0 or self.names.left < 0 or self.depth > MAX_DEPTH
                needs = NOT_KNOWN if is_too_much else self._needs(one)
                if needs is NOT_KNOWN:
                    return False
                waiting += needs
        finally:
            self.depth -= 1
        self.told |= seen
        return True

    # --- De qué depende cada valor ---

    def _bare(self, start: int, end: int) -> Part:
        """Sin los paréntesis que lo rodean, sin «await» y sin el tipo."""
        names, words = self.names, self.names.words
        while start < end:
            if words[start] in ("await", "...", "*", "**") or not names.is_js and words[start + 1] == "=" and (
                    names.kinds[start] == NAME and words[start] not in names.reserved):  # a(b=c)
                start += 2 if words[start + 1] == "=" else 1
            elif words[start] == "(" and names.mates[start] == end - 1 and words[end - 2] != "," and (
                    len(names.parts(start)) == 1):
                start, end = start + 1, end - 1
            else:
                break
        if names.is_js:
            for at in names.level(start, end):
                if words[at] in ("as", "satisfies") and at > start and names.is_value(at - 1) and not names.breaks[at]:
                    end = at
                    break
            end -= end > start and words[end - 1] == "!"
        return start, end

    def _choices(self, start: int, end: int) -> List[Part]:
        """Los valores entre los que se elige, sin lo que decide cuál."""
        names, words = self.names, self.names.words
        level = [at for at in names.level(start, end) if names.kinds[at] in (MARK, NAME)]
        found = [words[at] for at in level]
        if {"=>", "function", "lambda", "=", "for", "class"} & set(found):
            return [(start, end)]
        if names.is_js and "?" in found:
            first = level[found.index("?")]
            asked = 0
            for at in level[found.index("?"):]:
                asked += (words[at] == "?") - (words[at] == ":")
                if not asked:
                    return [(first + 1, at), (at + 1, end)]
        if not names.is_js and "if" in found and "else" in found:
            return [(start, level[found.index("if")]), (level[found.index("else")] + 1, end)]
        cuts = [at for at in level if words[at] in (("||", "&&", "??") if names.is_js else ("or", "and"))]
        return [*zip([start, *(at + 1 for at in cuts)], [*cuts, end])]

    def _needs(self, value: Value) -> Optional[List[Value]]:
        """Los valores que hay que saber para saber ese. NOT_KNOWN si no se puede."""
        names, words, kind = self.names, self.names.words, value.kind
        start, end = self._bare(value.start, value.end)
        if start >= end:
            return []
        if self.is_odd:
            names.spend(end - start)
            return [] if all(names.kinds[at] in (TEXT, PIECE, NUMBER) or words[at] in ("+", ",", "`", "(", ")", "[", "]")
                             for at in range(start, end)) else NOT_KNOWN
        choices = self._choices(start, end)
        if len(choices) > 1:
            return [Value(*one, kind) for one in choices]
        if self._added(start, end):
            return self._needed_by_list(start, end, kind) if kind not in WHOLE else [
                Value(*one, kind) for one in self._added(start, end)]
        joined = self._joined(start, end)
        if joined:
            return self._needed_by_text(*joined, kind)
        if kind == "code" and names.kinds[start] == TEXT:
            self._touch(words[start])
        is_alone = names.after(start) == end
        if words[start] == "[" and kind not in WHOLE or words[start] == "(" and is_alone and not names.is_js:
            return self._needed_by_list(start, end, kind)
        if end - start == 1 and names.kinds[start] == NAME or words[start + 1:end] == ["[", "0", "]"]:
            name = words[start]
            given = self._given(name) if name not in names.reserved and not names.module(name) else NOT_KNOWN
            if given:
                return self._needed(given, kind)
        if names.kinds[start] == NAME and words[start + 1] == "(" and names.after(start + 1) == end:  # f(a): lo que da f
            given = self._given(words[start]) if not names.module(words[start]) else NOT_KNOWN
            found = self._called(given, kind) if given else NOT_KNOWN
            if found is not NOT_KNOWN:
                return found
        if kind == "more":
            kind = "option"
        elif kind not in WHOLE:
            kind = "option" if words[start] == "[" and names.kinds[start + 1] == TEXT else "code"
        return self._scan(start, end, kind)

    def _needed_by_text(self, text: str, inner: List[Part], kind: str) -> Optional[List[Value]]:
        if kind == "env":
            return [Value(*one, kind) for one in inner]
        is_whole = kind in ("code", "args")  # importa todo, y no solo lo que está donde va un programa
        leads = {text.count(UNKNOWN, 0, found.end()) for found in LEADS_UNKNOWN.finditer(text)} if kind not in (
            "code", "args", "option", "more") else set()
        if any(name in self.names.places or name in self.names.written for name in LEADS_NAME.findall(text)):
            return NOT_KNOWN  # corre lo que hay en una variable, y este archivo le da algo
        if kind == "code":
            self._touch(text)
        if kind == "tagged":  # a cada cosa le pone comillas: importa si después la lee otro programa
            first = text.split()[:1]
            is_simple = not MANY.search(text.strip()) and not any(
                one.fullmatch(first[0]) for one in (INTERPRETER, PASSES)) if first and UNKNOWN not in first[0] else bool(
                    inner) and not MANY.search(text.strip()) and not self._may_be(self._programs(*inner[0]), INTERPRETER)
            if is_simple:
                return [Value(*one) for index, one in enumerate(inner) if index in leads]
        return [Value(*one, "code" if index in leads or is_whole else "option") for index, one in enumerate(inner)]

    def _needed_by_list(self, start: int, end: int, kind: str) -> Optional[List[Value]]:
        """De una lista que se corre, el programa. Si puede ser una Terminal, también lo que recibe."""
        names, words = self.names, self.names.words
        added = self._added(start, end)
        if names.after(start) < end and not added:
            return self._scan(start, end, "option" if names.kinds[start + 1] == TEXT else "code")
        parts = added or names.parts(start)
        if kind == "each" and added:
            return [Value(*one, kind) for one in added]
        if kind == "each":
            return [Value(*one, "each" if words[one[0]] in ("...", "*") else "order") for one in parts]
        if kind in ("shell", "tagged"):
            return [Value(*one, "option") for one in parts]
        if kind == "more" or not parts:
            return []
        parts = self._items((start, end))
        if not parts:
            return []
        if kind == "args":
            return [] if self._are_told(parts) else NOT_KNOWN
        programs = self._programs(*parts[0])
        rest = [parts[0]] * self._is_many(parts[0]) + parts[1:]
        if self._may_be(programs, INTERPRETER) and not self._are_told(rest) or not self._is_passed_told(programs, rest):
            return NOT_KNOWN
        return [Value(*parts[0])]

    def _are_told(self, parts: List[Part]) -> bool:
        """Lo que recibe una Terminal o Node: hasta el programa o el archivo que corre, y no las opciones de él."""
        is_program, before = False, ""
        for one in parts:
            if is_program:  # el programa, y lo que recibe: sh -c 'eval "$1"' _ a
                return self._is_known(Value(*one)) and all(
                    self._is_known(Value(*other, "option")) for other in parts[parts.index(one) + 1:])
            if not self._is_known(Value(*one, "code")):
                return False
            texts = NOT_KNOWN if self._is_many(one) else self._programs(*one)
            if texts is NOT_KNOWN and self._is_path(*one):
                return True
            is_program = self._may_be(texts, IS_PROGRAM)
            text = next(iter(texts)) if texts and len(texts) == 1 else ""
            is_value = TAKES_ONE.fullmatch(before) and not (before[-1] == "O" and re.search("[./]", text)) or (
                before == "-l" and A_LANGUAGE.fullmatch(text))
            before = "" if is_value else text
            if texts is not NOT_KNOWN and not is_value and not any(one[:1] == "-" for one in texts):
                return True
        return True

    def _is_path(self, start: int, end: int, depth: int = 0) -> bool:
        """Si es una ruta entera, que no puede ser una opción como «-e»."""
        names, (start, end) = self.names, self._bare(start, end)
        if start >= end or depth > MAX_DEPTH:
            return False
        if names.module_in(start, names.mates[end - 1] if names.words[end - 1] == ")" else end) in PATHS:
            return True
        given = self._given(names.words[start]) or () if end - start == 1 and names.kinds[start] == NAME else ()
        return bool(given) and all(one.how == "=" and self._is_path(one.start, one.end, depth + 1) for one in given)

    def _added(self, start: int, end: int) -> List[Part]:
        """En Python, las listas que junta a + ["b"]. Vacío si no se ve que sean listas: puede ser un texto."""
        names, words = self.names, self.names.words
        cuts = [] if names.is_js else [at for at in names.level(start, end) if words[at] == "+" and at > start]
        parts = [*zip([start, *(at + 1 for at in cuts)], [*cuts, end])] if cuts else []
        return parts if any(words[begin] == "[" and names.after(begin) == stop for begin, stop in parts) else []

    def _is_many(self, part: Part) -> bool:
        """Si es una lista que no se ve entera, con lo que hay en otra: ["git", ...a], y a + ["b"]."""
        words, (start, end) = self.names.words, part
        return words[start] in ("...", "*") or words[start - 1] == "+" or words[end] == "+"

    def _items(self, part: Part) -> List[Part]:
        """Lo que hay en una lista, con lo que hay en las que copia adentro: ["git", ...a], y a + ["b"]."""
        names, words = self.names, self.names.words
        start, end = self._bare(*part)
        added = self._added(start, end) if start < end else []
        if not added and (start >= end or words[start] not in ("[", "(") or names.after(start) != end):
            return []
        items: List[Part] = []
        for one in added or names.parts(start):
            begin, stop = self._bare(*one)
            is_copied = bool(added) or words[one[0]] in ("...", "*")
            if is_copied and words[begin] == "[":
                items += self._items(one)
            elif is_copied and stop - begin == 1 and names.kinds[begin] == NAME:
                given = self._given(words[begin]) or []
                wholes = [other for other in given if not self._is_grown(other)]
                whole = self._items((wholes[0].start, wholes[0].end)) if len(wholes) == 1 and wholes[0].how == "=" else []
                items += [*whole, one] if len(given) > 1 else whole or [one]  # lo que se le agregó puede ir en otro orden
            else:
                items.append(one)
        return items

    def _all_items(self, part: Part) -> List[Part]:
        """Lo que hay en una lista, también si tiene un nombre, y lo que se le agrega después."""
        items, (start, end) = self._items(part), self._bare(*part)
        if items or end - start != 1 or self.names.kinds[start] != NAME:
            return items
        for one in self._given(self.names.words[start]) or ():
            is_one = one.how not in ("=", "told", "module", "function")
            items += self._items((one.start, one.end)) or [(one.start, one.end)] * is_one
        return items

    def _is_grown(self, given: Given) -> bool:
        """Si es algo que se agrega al final de una lista: lo primero que tiene sigue siendo lo mismo."""
        names, words, at = self.names, self.names.words, given.start
        return given.how == "pushed" or given.how == "more" and not names.is_js or given.how == "part" and (
            words[at - 1] in ("(", ",", "...", "*") and words[names.inside[at] - 1] in ADDS)

    def _needed(self, given: List[Given], kind: str) -> Optional[List[Value]]:
        """Los valores que hay que saber de lo que recibe un nombre."""
        if sum(one.how in ("=", "told") for one in given) > MAX_VALUES:
            return NOT_KNOWN
        needs: List[Value] = []
        is_written = kind in ("order", "args") and any(
            one.how in ("=", "told") and self._says_what_runs(one, kind) for one in given)
        each = {"args": "code"}.get(kind, kind if kind in WHOLE else "each")
        for one in given:
            if one.how == "module":
                return None
            if one.how == "function":
                found = self._returns(one.start, one.end, kind)
                if found is NOT_KNOWN:
                    return NOT_KNOWN
                needs += found
            elif one.how in ("=", "told"):
                needs.append(Value(one.start, one.end, kind))
            elif one.how == "part" or one.how == "placed":
                needs.append(Value(one.start, one.end, each if one.how == "part" or each != "each" else "order"))
            elif not is_written:
                needs.append(Value(one.start, one.end, "option" if one.how == "more" else each if each != "each" else "order"))
            elif one.how == "more" and kind == "order":
                needs.append(Value(one.start, one.end, "more"))
        return needs

    def _says_what_runs(self, given: Given, kind: str) -> bool:
        """Si empieza con el nombre de un programa: "git ", o ["git", …]. Lo que recibe Node, con el de un archivo."""
        items = self._items((given.start, given.end))
        texts = self._programs(*(items[0] if items else (given.start, given.end)))
        if not texts or kind == "args" and not items:
            return False
        if kind == "args":
            return not any(one.startswith("-") or UNKNOWN in one for one in texts)
        return all(one.split() and not INTERPRETER.fullmatch(one.split()[0]) for one in texts)

    # --- Lo que tiene un valor ---

    def _scan(self, start: int, end: int, kind: str) -> Optional[List[Value]]:
        """Los nombres que tiene, si todo lo demás es de estas formas."""
        names, words = self.names, self.names.words
        needs: List[Value] = []
        at: Optional[int] = start
        while at is not NOT_KNOWN and at < end:
            self.left -= 1
            if names.kinds[at] == NAME:
                at = self._read(at, start, end, kind, needs)
            elif names.opens(at):
                at = self._group(at, end, kind, needs)
            elif names.kinds[at] == LINE or words[at] in ("@", "#", ";"):
                return NOT_KNOWN
            else:
                at += 1
        return NOT_KNOWN if at is NOT_KNOWN else needs

    def _group(self, at: int, end: int, kind: str, needs: List[Value]) -> Optional[int]:
        """Lo que hay entre paréntesis, en una lista o en un objeto. Devuelve lo que sigue, o NOT_KNOWN si no se sabe."""
        names, words = self.names, self.names.words
        after = names.after(at)
        is_asked = names.is_value(at - 1)
        if words[at] == "(":
            if names.is_js and names.function_of(at):
                return self._literal(at, end, kind, needs)
            needs += (Value(*one, kind) for one in names.parts(at))
            return NOT_KNOWN if is_asked else after  # (a)(b)
        if words[at] == "[":
            needs += (Value(*one, "code" if is_asked else kind) for one in names.parts(at))
            return NOT_KNOWN if is_asked and words[after] in ("(", "`", "?.") else after  # a[b](c)
        if words[at] == "{":
            for one in names.parts(at):
                stop = next((place for place in names.level(*one) if words[place] in (":", "(")), one[1])
                is_method = stop < one[1] and words[stop] == "(" and names.is_js and stop - one[0] == 1  # { a(b) {…} }
                if is_method or words[one[0]] in ("get", "set", "async", "static") and stop - one[0] > 1:
                    return NOT_KNOWN
                if stop < one[1] and names.kinds[one[0]] != NAME:
                    needs.append(Value(one[0], stop, "code"))
                needs.append(Value(stop + 1 if stop < one[1] else one[0], one[1], kind))
            return after
        if is_asked and names.is_js:  # a`b`
            return NOT_KNOWN
        joined = self._joined(at, after)
        needs += (Value(*one, kind) for one in joined[1]) if joined else ()
        return after

    def _read(self, at: int, start: int, end: int, kind: str, needs: List[Value]) -> Optional[int]:
        """Lo mismo, con un nombre."""
        names, words = self.names, self.names.words
        word, after = words[at], words[at + 1]
        call = at + 1 + (after == "?.")
        is_called = words[call] == "(" and names.kinds[call] == MARK
        if at > start and words[at - 1] in (".", "?."):
            written = names.written_to(word)
            if not is_called:
                needs += (Value(*one, "code") for one in written)
                return NOT_KNOWN if after == "`" else at + 1
            needs += (Value(*one, "code") for one in names.parts(call))
            is_told = word in METHODS or self.can_read and word in READS
            return names.after(call) if is_told and not written and not self.is_patched else NOT_KNOWN
        if after == "=>" or word in ("function", "async") and names.is_js:
            return self._literal(at, end, kind, needs)
        if word in (JS_ALLOWED if names.is_js else PY_ALLOWED):
            return at + 1
        if word == "import" and after == "." and words[at + 2] == "meta" and words[at + 4] in OF_IMPORT:
            return at + 5
        module = "require" if word == "require" and names.is_js and names.is_require() else "" if (
            word in names.reserved or self.is_open and not names.uses(word).is_declared) else names.module(word)
        if module:
            return self._read_module(module, at, kind, needs)
        given = self._given(word) if word not in names.reserved else None
        if not given or words[at - 1] == "new":  # lo que guarda en «this» no se sigue
            return NOT_KNOWN
        found = self._called(given, kind) if is_called else self._needed(given, kind)
        needs += found or ()
        return NOT_KNOWN if found is NOT_KNOWN or after == "`" else names.after(call) if is_called else at + 1

    def _read_module(self, name: str, at: int, kind: str, needs: List[Value]) -> Optional[int]:
        """Lo que da Node o Python: process.platform, path.join(a, "b")."""
        names, words = self.names, self.names.words
        values, functions = (JS_VALUES, JS_FUNCTIONS) if names.is_js else (PY_VALUES, PY_FUNCTIONS)
        at += 1
        after = names.after(at)
        if name == "module.createRequire" and words[at] == "(" and words[after:after + 2] == [".", "resolve"]:
            name, at = "require.resolve", after + 2
        while name not in values and (name not in functions or words[at] == "."):
            if kind == "env" and name in ENVIRONMENT:
                while names.chain(at)[0] > at or words[at] == "(":  # process.env.A.trim(), y os.environ.get("A", b)
                    needs += (Value(*one, kind) for one in names.parts(at)) if words[at] == "(" else ()
                    at = names.after(at) if words[at] == "(" else names.chain(at)[0]
                return at
            if words[at] != "." or names.kinds[at + 1] != NAME:
                if name in ("process.argv", "sys.argv") and words[at:at + 3] == ["[", "0", "]"]:
                    return at + 3
                break
            if names.written_to(words[at + 1]):
                return NOT_KNOWN
            name, at = f"{name}.{words[at + 1]}", at + 2
        if self.changed and any(name == one or name.startswith(one + ".") for one in self.changed):
            return NOT_KNOWN
        if name in values:
            return at
        if words[at] == "`" and name == "String.raw":
            return at
        if words[at] != "(":
            return at if name in functions else NOT_KNOWN  # a.map(String)
        parts = names.parts(at)
        texts = [words[one] for one in range(*parts[0]) if names.kinds[one] in (TEXT, PIECE)] if parts else []
        if name in READERS and self.can_read and texts and not any(map(ELSEWHERE.match, texts)):
            needs += (Value(*one, "code") for one in parts)
            return names.after(at)
        if name in functions and not self.is_patched:
            is_folder = name in ("path.join", "path.resolve") and names.kinds[parts[-1][0]] == TEXT if parts else False
            for one in parts:
                given = self.names.uses(words[one[0]]).given if one[1] - one[0] == 1 and is_folder else []
                if not given or any(other.how != "module" for other in given):  # de otro archivo, solo se cree una carpeta
                    needs.append(Value(*one, kind))
            return names.after(at)
        if name == "Object.assign" and parts and words[parts[0][0]] == "{" and not self.is_patched:
            needs += (Value(*one, kind) for one in parts)  # una copia nueva
            return names.after(at)
        is_git = kind == "option" and not self.has_another and name in OF_ORDER
        return names.after(at) if is_git and parts and self._is_git(parts) else NOT_KNOWN

    def _is_git(self, parts: List[Part]) -> bool:
        items = self._items(parts[0]) or parts[:1]
        texts = [self._joined(*one) or (self.names.words[one[0]].strip("\"'"), [], one)[:2] for one in items]
        return not any(inner for _, inner in texts) and bool(OF_GIT.fullmatch(" ".join(text for text, _ in texts)))

    def _called(self, given: List[Given], kind: str) -> Optional[List[Value]]:
        """Lo que hay que saber de lo que da una función de este archivo."""
        needs: List[Value] = []
        for one in given:
            if one.how == "function":
                found = self._returns(one.start, one.end, kind)
                if found is NOT_KNOWN:
                    return NOT_KNOWN
                needs += found
            elif one.how != "=" or not self._is_function(one.start) or (
                    self._literal(one.start, one.end, kind, needs) is NOT_KNOWN):
                return NOT_KNOWN
        return needs

    def _is_function(self, at: int) -> bool:
        names, words = self.names, self.names.words
        return names.is_js and (words[at] in ("function", "async") or words[at + 1] == "=>" or words[at] == "(" and bool(
            names.function_of(at)))

    def _literal(self, at: int, end: int, kind: str, needs: List[Value]) -> Optional[int]:
        """Lo que da una función escrita ahí. Devuelve lo que sigue, o NOT_KNOWN si no se sabe."""
        names, words = self.names, self.names.words
        level = names.level(at, end)
        stop = next((one for one in level if words[one] in ("=>", "function")), -1)
        if stop < 0 or words[stop + 1] == "*":
            return NOT_KNOWN
        body = stop + 1
        if words[stop] == "function":
            body = next((one for one in level if words[one] == "{"), -1)
        if body < 0:
            return NOT_KNOWN
        if words[body] != "{":
            last = names.end_of(body, end)
            needs.append(Value(body, last, kind))
            return last
        found = self._returns(body, names.mates[body], kind)
        needs += found or ()
        return NOT_KNOWN if found is NOT_KNOWN else names.after(body)

    def _returns(self, start: int, end: int, kind: str) -> Optional[List[Value]]:
        """Lo que devuelve lo que hay ahí. En Python, hasta donde termina la función."""
        names = self.names
        if not names.is_js:
            end = self._end_of_body(start)
        places = names.places.get("yield", [])
        if bisect_right(places, start) < bisect_left(places, end):
            return NOT_KNOWN
        places = names.places.get("return", [])
        places = places[bisect_left(places, start):bisect_right(places, end)]
        if not places:  # no da nada, o es una forma que no se entiende
            return NOT_KNOWN
        return [Value(at + 1, names.end_of(at + 1), kind) for at in places
                if names.kinds[at + 1] != LINE and not names.breaks[at + 1]]

    def _end_of_body(self, start: int) -> int:
        names, code = self.names, self.names.pieces.code

        def column(at: int) -> int:
            last, start = self.starts[at - 1] if at else 0, self.starts[at]
            return start - max(last - 1, code.rfind("\n", last, start), code.rfind("\r", last, start))
        own = column(start - (names.words[start - 1] == "async"))
        end = next((at for at in range(start + 1, len(names.words) - 1) if names.kinds[at - 1] == LINE and column(at) <= own),
                   len(names.words) - 1)
        names.spend(end - start)
        return end

    # --- Qué recibe cada nombre ---

    def _given(self, name: str) -> Optional[List[Given]]:
        """Lo que recibe un nombre. NOT_KNOWN si puede recibir algo más."""
        if name not in self.known:
            self.known[name] = NOT_KNOWN
            uses = self.names.uses(name)
            if uses.is_all and name not in self.touched and (uses.is_declared or not self.is_open) and (
                    self._is_scalar_name(name) or all(self._is_kept(at, uses) for at in uses.reads)):
                self.known[name] = uses.given
        return self.known[name]

    def _touch(self, text: str) -> None:
        """Un texto que se ejecuta como código puede cambiar los nombres que tiene."""
        self.touched.update(re.findall(r"[^\W\d][\w$]*", text) if "=" in text else ())

    def _is_scalar_name(self, name: str) -> bool:
        """Si lo que tiene no se puede cambiar por dentro, como un texto: solo cambia si se le da otra cosa."""
        names = self.names
        if name not in self.scalar:
            self.scalar[name] = True  # a = a + "b"
            given = names.uses(name).given
            self.scalar[name] = all(one.how in ("function", "module", "more") or one.how in ("=", "told") and self._is_scalar(
                one.start, one.end) or one.how == "part" and names.words[one.start] in ("[", "(") and self._is_flat(one)
                for one in given)
        return self.scalar[name]

    def _is_scalar(self, start: int, end: int) -> bool:
        names, words = self.names, self.names.words
        start, end = self._bare(start, end)
        if start >= end:
            return True
        choices = self._choices(start, end)
        if len(choices) > 1:
            return all(self._is_scalar(*one) for one in choices)
        if self._joined(start, end) or self._is_function(start) or names.kinds[start] in (NUMBER, PATTERN) or words[start] in (
                "!", "-", "not", "true", "false", "null", "True", "False", "None", "undefined", "typeof"):
            return True
        if end - start == 1:
            return names.kinds[start] == TEXT or names.kinds[start] == NAME and (
                names.module(words[start]) != "" or bool(names.uses(words[start]).given) and self._is_scalar_name(words[start]))
        level = list(names.level(start, end))
        last = level[-1]
        if words[last] == "[" and last > start:  # a.split(",")[0]
            return self._is_split(start, last)
        if words[last] == "(" and names.kinds[last - 1] == NAME:
            method = words[last - 1]
            name = names.module_in(start, last)
            if name:
                return name in (JS_FUNCTIONS - JS_LISTS if names.is_js else PY_FUNCTIONS - PY_LISTS)
            return words[last - 2] in (".", "?.") and (method in TO_TEXT or method in SAME and (
                self._is_scalar(start, last - 2) or method not in STILL_MANY and self._is_split(start, last - 2)))
        return words[last] in ("length", "name") or names.module_in(start, end) in (JS_VALUES if names.is_js else PY_VALUES)

    def _is_split(self, start: int, end: int, depth: int = 0) -> bool:
        """Si es una lista de textos que salió de otro: a.split(","), y también a.split(",").filter(b)."""
        names, words = self.names, self.names.words
        start, end = self._bare(start, end)
        if end - start == 1 and names.kinds[start] == NAME:
            name = words[start]
            if name not in self.splits:
                self.splits[name] = False  # mientras se busca
                given = names.uses(name).given
                self.splits[name] = bool(given) and depth < MAX_DEPTH and all(
                    one.how in ("=", "told") and self._is_split(one.start, one.end, depth + 1) for one in given)
            return self.splits[name]
        group = names.mates[end - 1]
        if words[end - 1] != ")" or group < start + 2 or words[group - 2] not in (".", "?."):
            return False
        return words[group - 1] in ("split", "rsplit", "splitlines") or words[group - 1] in (
            "filter", "slice", "sort", "reverse", "copy") and self._is_split(start, group - 2, depth + 1)

    def _is_kept(self, at: int, uses: Uses) -> bool:
        """Si ahí solo se mira una lista o un objeto, y nadie más lo puede cambiar después."""
        names, words = self.names, self.names.words
        is_flat = all((one.how in ("=", "told", "placed") or self._is_grown(one)) and self._is_flat(one) for one in uses.given)
        asked = self._asked(at)
        if asked is NOT_KNOWN:
            return False
        end, is_another = asked
        if is_another:
            return True
        before, after, group = words[at - 1], words[end], names.inside[at]
        if after == "=" or after in CHANGES or after in CHOOSES:  # a.reverse()[0] = b
            return False
        if end > at + 1 and is_flat:
            return True
        opener = words[group] if group >= 0 else ""
        if before in ("!", "typeof", "not", "===", "!==", "==", "!=", "instanceof", "is") or after in (
                "===", "!==", "==", "!=", "instanceof", "is") or opener in ("${", "f{"):
            return True
        if before in ("...", "*", "**", "of", "in", "+", "+=") or after == "+":
            return is_flat or after == "+" and before in ("(", ",") and opener == "(" and self._is_run(at)
        if opener == "(" and (before in ("(", ",") and after in (",", ")") or not names.is_js and before == "="):
            called = words[group - 1]
            if called in ("if", "while", "switch"):
                return True
            if called in SHOWS and not names.defined(called) and not names.written_to(called) or self._is_run(at):
                return True
            module = names.module_in(names.start_of(group), group)
            if module[:3] == "fs.":
                return called not in CHANGES_ITS_OWN
            return (is_flat or module not in JS_LISTS | PY_LISTS) and module in (JS_FUNCTIONS if names.is_js else PY_FUNCTIONS)
        if opener == "{" and end == at + 1 and names.is_js and self._is_setting_of_run(at):  # spawn(a, { env })
            return True
        return after in ("?", "&&") and opener != "" and before in ("(", ",")

    def _asked(self, at: int) -> Optional[Tuple[int, bool]]:
        """Dónde termina lo que se le pide ahí, y si lo que eso da ya no es de ella: a.join(",") es otro texto."""
        names, words, end = self.names, self.names.words, at + 1
        while words[end] in (".", "?.", "[", "!") and names.kinds[end] == MARK and not (
                words[end] == "[" and names.breaks[end]):
            if words[end] not in (".", "?.") or words[end + 1] == "[":
                end = names.after(end)
                continue
            member, is_called = words[end + 1], words[end + 2] == "("
            if is_called and not self._is_only_told_two(end + 2):
                return NOT_KNOWN
            if is_called and (self.can_read and member in READS or member in TO_TEXT):
                return end, True
            # json.loads(a, object_hook=b.update)
            if member not in METHODS if is_called else member in ADDS | PLACES | CALLS_THEM:
                return NOT_KNOWN
            end = names.after(end + 2) if is_called else end + 2
        return end, False

    def _is_setting_of_run(self, at: int) -> bool:
        """Si es una de las opciones que recibe la función que corre una orden: spawn(a, { env: b })."""
        names, words, group = self.names, self.names.words, self.names.inside[at]
        is_value = words[at + 1] in (",", "}") and (words[at - 1] in ("{", ",") or words[at - 1] == ":" and (
            words[at - 3] in ("{", ",")))
        return is_value and words[group - 1] in ("(", ",") and names.inside[group] >= 0 and (
            words[names.inside[group]] == "(") and self._is_run(group)

    def _is_only_told_two(self, group: int) -> bool:
        """Si a las funciones que recibe a.map(b) no les llega la lista: es lo tercero que les da."""
        names = self.names
        for start, end in names.parts(group):
            names.spend(end - start)
            starts = names.defined(names.words[start]) if end - start == 1 else [
                one for one in names.level(start, end) if names.words[one] == "("][:1] if self._is_function(start) else []
            if any(len(names.parts(one)) > 2 for one in starts if names.words[one] == "(") or any(
                    names.words[one] in ("arguments", "...") for one in range(start, end)):
                return False
        return True

    def _is_run(self, at: int) -> bool:
        """Si lo que recibe eso corre una orden, y no cambia la lista que le dan."""
        names = self.names
        places = names.told_as(at)
        if places:  # function run(a) { spawn("sh", a) }
            name = names.words[places[0]]
            uses = names.uses(name)
            if name in self.kept:
                return self.kept[name]
            self.kept[name] = True  # mientras se busca
            self.kept[name] = len({names.words[one] for one in places}) == 1 and uses.is_all and all(
                one.how in ("=", "told") for one in uses.given) and all(self._is_kept(one, uses) for one in uses.reads)
            return self.kept[name]
        return places is not None and bool(RUNS.fullmatch(names.words[names.inside[at] - 1]) and not (
            names.is_js and names.words[names.inside[at] - 1] == "call"))

    def _is_flat(self, given: Given) -> bool:
        """Si es una lista de textos: nada de adentro se puede cambiar sin darle otra cosa a ella."""
        names, words = self.names, self.names.words
        start, end = self._bare(given.start, given.end)
        if self._is_scalar(start, end) or self._is_split(start, end) or names.module_in(start, end) in ENVIRONMENT:
            return True
        if words[start] not in ("[", "(", "{") or names.after(start) != end:
            return False
        for begin, stop in names.parts(start):
            if words[start] == "{":
                begin = begin + 2 if words[begin + 1] == ":" else begin
            is_copied = words[begin] in ("...", "*", "**")
            begin, stop = self._bare(begin, stop)
            for one in self._choices(begin, stop):
                if not self._is_scalar(*one) and not (is_copied and self._is_flat(Given("=", *one))):
                    return False
        return True

    def _calls_with(self, parts: List[Part]) -> Optional[List[List[Part]]]:
        """Lo que recibe en cada llamada una función que solo lo pasa: function run(command, args) { spawn(command, args) }. Si
        no es una de esas, None."""
        names, words = self.names, self.names.words
        if self.is_odd or len(parts) < 2 or any(end - start != 1 or names.kinds[start] != NAME for start, end in parts[:2]):
            return None
        first, second = words[parts[0][0]], words[parts[1][0]]
        for name in (first, second):
            uses = names.uses(name)
            if not uses.is_all or not uses.given or any(one.how not in ("told", "=") for one in uses.given):
                return None
        for at in names.places[first]:
            group = names.inside[at]
            function = names.function_of(group) if group >= 0 and words[group] == "(" else None
            own = names.parts(group) if function else []
            named = [words[one[0]] for one in own]
            if first in named and second in named and own[named.index(first)][0] == at:
                calls = names.calls_of(function) if function else None
                indexes = named.index(first), named.index(second)
                if not calls or any("..." in {words[one[0]] for one in call} for call in calls) or any(
                        one.how == "=" and not own[indexes[0]][0] <= one.start < own[indexes[1]][1]
                        for name in (first, second) for one in names.uses(name).given):
                    return None
                return [[*(call[one] if one < len(call) else own[one] for one in indexes), *parts[2:]] for call in calls]
        return None

    # --- Qué programa es ---

    @staticmethod
    def _may_be(programs: Optional[Set[str]], pattern: "re.Pattern[str]") -> bool:
        return programs is NOT_KNOWN or any(pattern.fullmatch(one) for one in programs)

    def _programs(self, start: int, end: int, depth: int = 0) -> Optional[Set[str]]:
        """Los textos que puede ser. De uno que no se ve entero, con una marca en lo que falta."""
        names, words = self.names, self.names.words
        start, end = self._bare(start, end)
        if start >= end or depth > MAX_DEPTH or self.left < 0:
            return NOT_KNOWN
        self.left -= STEP
        choices = self._choices(start, end)
        if len(choices) > 1:
            return self._programs_of(choices, depth)
        if self._is_split(start, end) and names.kinds[start] == TEXT:  # "ls -l".split()
            return {words[start].strip("\"'").strip().split(" ")[0]}
        joined = self._joined(start, end)
        if joined:
            return {joined[0]}
        if end - start == 1 and names.kinds[start] == TEXT:
            return {words[start].strip("\"'")}
        module = names.module_in(start, end)
        if self._is_this_one(start, end):
            return {"node" if names.is_js else "python"}
        if words[start] == "[" or self._added(start, end):
            items = self._items((start, end))
            return self._programs(*items[0], depth + 1) if items else NOT_KNOWN
        if end - start == 1 and names.kinds[start] == NAME and not module:
            name = words[start]
            if name not in self.programs:
                self.programs[name] = NOT_KNOWN  # mientras se busca: a = b, b = a
                given = self._given(name) or []
                wholes = [(one.start, one.end) for one in given if one.how in ("=", "told")]
                is_grown = len(wholes) < len(given)
                if wholes and all(one.how in ("=", "told") or self._is_grown(one) for one in given) and not (
                        is_grown and not all(map(self._items, wholes))):
                    self.programs[name] = self._programs_of(wholes, depth)
            return self.programs[name]
        if words[end - 1] == ")":  # path.join(a, "b")
            group = names.mates[end - 1]
            parts = names.parts(group)
            module = names.module_in(start, group)
            if module in ("str", "String") and len(parts) == 1:
                return self._programs(*parts[0], depth + 1)
            if parts and (module in WITH_THE_NAME or module == "shutil.which" and len(parts) == 1):
                found = self._programs(*parts[-1], depth + 1)
                return NOT_KNOWN if found is NOT_KNOWN else {f"{UNKNOWN}/{one}" for one in found}
        return NOT_KNOWN

    def _programs_of(self, parts: List[Part], depth: int) -> Optional[Set[str]]:
        """Los de todos esos. Con uno que no se vea ya no hace falta mirar los demás."""
        texts: Set[str] = set()
        for one in parts:
            found = self._programs(*one, depth + 1)
            if found is NOT_KNOWN:
                return NOT_KNOWN
            texts |= found
        return texts

    def _is_this_one(self, start: int, end: int) -> bool:
        """Si es el mismo Node o Python que ya está corriendo."""
        names = self.names
        return names.module_in(start, end) in THIS_ONE or names.words[end - 3:end] == ["[", "0", "]"] and (
            names.module_in(start, end - 3) == "process.argv")

    def _joined(self, start: int, end: int) -> Optional[Tuple[str, List[Part]]]:
        """El texto que arma «"a" + b», con una marca en lugar de lo que no está escrito, y dónde está cada cosa de esas. None
        si no arma ninguno."""
        names, words, at = self.names, self.names.words, start
        text, inner, is_text = "", [], False
        while at < end:
            stop = next((one for one in names.level(at, end) if words[one] == "+" and one > at), end)
            found = self._written(at, stop)
            is_text = is_text or found is not None or (at, stop) != (start, end) and words[at] not in ("[", "(") and (
                words[start] != "[")
            text += found[0] if found else UNKNOWN
            inner += found[1] if found else [(at, stop)]
            at = stop + 1
        return (text, inner) if is_text else None

    def _written(self, start: int, end: int) -> Optional[Tuple[str, List[Part]]]:
        """Lo mismo, de algo escrito entre comillas y nada más. En Python también "a" "b", "%s" % b y "{}".format(b)."""
        names, words, at = self.names, self.names.words, start
        text, inner = "", []
        while at < end:
            if names.kinds[at] == TEXT:
                word = words[at].lstrip("rbuRBU")
                size = 3 if word[:3] in ('"""', "'''") else 1
                text += word[size:-size]
                at += 1
            elif names.opens(at) and words[at] not in ("(", "[", "{"):
                more = self._filled(at)
                text, inner, at = text + more[0], inner + more[1], names.after(at)
            elif at > start and not inner and words[at] == "%" and not names.is_js:
                inner = [(at + 1, end)] * len(FORMATS.findall(text))
                text, at = FORMATS.sub(UNKNOWN, text), end
            elif at > start and not inner and words[at:at + 3] == [".", "format", "("] and not names.is_js:
                inner = [(at + 3, names.mates[at + 2])] * len(FIELDS.findall(text))
                text, at = FIELDS.sub(UNKNOWN, text), names.after(at + 2)
            else:
                return None
        return text, inner

    def _filled(self, at: int) -> Tuple[str, List[Part]]:
        """Lo mismo, de un texto que tiene «${…}»."""
        names, text, inner = self.names, "", []
        for one in names.level(at + 1, names.mates[at]):
            if names.opens(one):
                text += UNKNOWN
                inner.append((one + 1, names.mates[one]))
            else:
                text += names.words[one]
        return text, inner
