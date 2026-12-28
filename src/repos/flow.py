"""Lo que pasa de una orden de la Terminal a otra: por un «|», en una variable, en un archivo o en una función, hasta que
algo lo ejecuta.

shell.py ya separó las órdenes, y commands.py dice qué hace cada programa.
"""
import os
import re
import sys
from contextlib import suppress
from itertools import product
from posixpath import join, normpath
from typing import Callable, Dict, Iterable, Iterator, List, NamedTuple, Optional, Sequence, Set, Tuple

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE]

from domains import TooMuchWork  # noqa: E402
from folders import Folders  # noqa: E402
from net import DECODE, DOWNLOAD, places_in  # noqa: E402
from shell import (  # noqa: E402
    AGAIN, LITERAL, NOT_SEEN, ORDER, STDIN, Command, Shell, Source, Word, Work, as_is, size_of, together,
)

MAX_VALUE = 2000  # letras de una variable que se ponen donde se usa
MAX_READINGS = 1000  # de una orden, cuando sus variables pueden tener varios valores
MAX_NESTED = 5  # textos que se ejecutan, uno dentro de otro: eval "eval …"
NOTE = 20  # lo que cuesta anotar una palabra o un valor, en letras
MAX_COMMAND = 2000  # letras de la orden que descarga algo que se guardan
MAX_WRAPPERS = 20  # sudo env nice …
MAX_PARTS = 50  # carpetas de una ruta
MAX_PATH = 4096  # letras de una ruta: ningún sistema abre una más larga
MAX_TWICE = 4_000_000  # lo que puede costar un texto para leerlo otra vez
MAX_DANGERS = 100  # más ya no dicen nada nuevo

WORD = re.compile(r"[^\s\"'`;&|()<>=,\[\]{}]{1,1000}")
OTHER_SHEBANG = re.compile(r"#![^\n]{0,500}\b(python|node|ruby|perl|php)")
VERSION = re.compile(r"(python|pypy|ruby|perl|php|node|lua)[\d.]{1,9}")
QUERY = re.compile(r"[$`]\(?\s{0,9}(?:command\s{1,9}-v|which|type\s{1,9}-p)\s{1,9}([\w./-]{1,99})\s{0,9}[)`]")  # $(which bash)
PROGRAMS = ("curl", "wget", "sh", "bash", "zsh", "python", "node", "base64", "nc", "osascript")
ANY_LETTER = re.compile(r"\?|\[[^\]]{1,20}\]|\*|\w")  # /usr/bin/cur?
# Lo que va delante de un programa, y sus opciones que llevan un valor
WRAPPERS = {
    "sudo": "ugpChUrtDRT", "doas": "uC", "env": "uCP", "exec": "a", "nohup": "", "command": "", "builtin": "", "nice": "n",
    "arch": "", "xargs": "InPLsdEJR", "caffeinate": "tw", "setsid": "", "stdbuf": "ioe", "timeout": "ks", "gtimeout": "ks",
    "script": "t", "busybox": "", "noglob": "", "nocorrect": "", "time": "fo", "ionice": "cnp", "winpty": "", "unbuffer": "",
    "then": "", "do": "", "else": "", "&": "", "start-process": "", "cross-env": "", "cross-env-shell": "",
}
WITH_VARIABLES = {"env", "sudo", "xargs", "cross-env", "cross-env-shell"}
LONG_VALUES = {"--" + name for name in (
    "user group chdir unset replace max-args output output-dir output-document header data data-raw data-binary "
    "request url proxy connect-timeout max-time retry retry-delay user-agent referer cookie cacert cert key "
    "write-out form proto resolve config range directory directory-prefix branch depth package call from registry "
    "require import loader experimental-loader conditions prefix workspace cwd dir filter rcfile init-file signal "
    "kill-after").split()}
DECLARES = {"export", "local", "declare", "readonly", "typeset"}
LOADERS = {"NODE_OPTIONS": "node", "BASH_ENV": "bash"}  # lo que cada uno carga antes que cualquier programa
STDIN_FILES = {"-", "/dev/stdin", "/dev/fd/0", "/proc/self/fd/0"}
STDOUT_FILES = {"-", "/dev/stdout", "/dev/fd/1", "/proc/self/fd/1"}
NOT_A_FILE = {"", "-", "null", "stdout", "stderr", "tty", ".", ".."}  # «-o /dev/null» no guarda nada
STARTUP = re.compile(  # lo que la Terminal o git corren solos después
    r"(?:\A|/)(?:\.(?:zshrc|zshenv|zprofile|zlogin|bashrc|bash_profile|bash_login|profile)|\.git/hooks/[\w-]{1,30}"
    r"|etc/profile)\Z")
AT_START = re.compile(r"/Launch(?:Agents|Daemons)/[^/]{1,300}\Z")  # y lo que corre macOS
ASSIGN = re.compile(r"([A-Za-z_]\w*)\+?=")
NAME = re.compile(r"\w+")
VARIABLE = re.compile(r"\$(?:(\w+)|\{(\w+)(?:\[[@*\d]{1,9}\])?\})")
VALUE = re.compile(rf"{VARIABLE.pattern}|\$\{{(\w+):?[-=]([^{{}}$`]*)\}}")  # también ${A:-b}
WHOLE = re.compile(  # una variable y nada más: «$A», «${A[@]}», «${A:-b}», y la de PowerShell, «$a.Content»
    r"\$(?:(\w+|[@*])(?:\.\w+){0,3}|\{(?:\([^()]{0,20}\))?!?(\w+|[@*])[^{}]*\})")
AS_TEXT = re.compile(r"[;|&<>(){}`\n]")  # en un `alias`: no es una orden sola
GIVEN = re.compile(r"\d{1,3}|[@*]")  # «$1» y «$@»: lo que le dan a una función
IS_GIVEN = re.compile(r"\$(?:([\d@*])|\{([\d@*]{1,3})[^{}]{0,200}\})")
IS_NAMED = re.compile(IS_GIVEN.pattern + r"[^/]{0,300}\Z")  # «$1», y no «$1/a.sh»
SOCKET = re.compile(r"/dev/(?:tcp|udp)/")
# Una dirección en la que se lee a qué servidor va: lo que siga no lo cambia
IN_SIGHT = re.compile(r"\w{2,9}://(?:[^\s/@]{1,300}@)?[^\s/$`@]{1,300}/")
SCHEME = re.compile(r"\w{2,9}://")
COLOR = re.compile(r"\x1b\[[\d;]*[A-Za-z]")
LETTER = re.compile(r"\\(?:(?:x|u00)([0-9a-fA-F]{1,2})|0?([0-7]{3}))")
# Lo que un proyecto se hace a sí mismo no salió de un archivo que se descargó, si ya corrió algo que lo pudo hacer
OLDER = {".venv", "venv", "node_modules"}  # pueden estar de antes: npm hace la suya, y después corre un postinstall
MADE = OLDER | {"dist", "build", "out", "target"}
MAKERS = {"npm", "pnpm", "yarn", "bun", "npx", "bunx", "pnpx", "make", "gmake", "cmake", "ninja", "python", "virtualenv", "uv",
          "pip", "pip3", "pipenv", "poetry", "cargo", "go", "swift", "tsc"}
# Estos no hacen nada que después se ejecute: lo que sigue también corre apenas se abre
QUICK = {"tar", "bsdtar", "gtar", "unzip", "chmod", "rm", "mkdir", "echo", "printf", "ls", "cat", "pwd", "date", "sleep", "set",
         "true", ":", "test", "[", "[["}


def _fits(name: str, pattern: List[str]) -> bool:
    """Si ese nombre es uno de los de «cur?» o «c*l». A mano: con muchos «*», una expresión regular no termina."""
    places = {0}  # hasta dónde se pudo leer el nombre
    for piece in pattern:
        if piece == "*":
            places = set(range(min(places), len(name) + 1))
        else:
            is_any, is_not = piece == "?", piece[1:2] in ("!", "^")
            places = {place + 1 for place in places if place < len(name) and (
                is_any or name[place] == piece or piece[0] == "[" and ("-" in piece or (name[place] in piece[1:-1]) != is_not))}
        if not places:
            return False
    return len(name) in places


def letter_of(found: "re.Match[str]") -> str:
    return chr(int(found[1], 16) if found[1] else int(found[2], 8) & 255)


def is_spelled(text: str) -> bool:
    """Si esconde unas letras detrás de su número. Los colores, «\\033[1m», y las que no son de una orden, como
    «\\342\\236\\234», no esconden nada."""
    letters = COLOR.sub("", "".join(letter_of(found) for found in LETTER.finditer(text)))
    return len(letters) > 2 and sum(one.isalnum() and one.isascii() for one in letters) > 1


def is_spelled_in(command: Command) -> bool:
    """curl $'\\x68\\x74…'"""
    text = command.text[:MAX_COMMAND]
    return "$'" in text and is_spelled(text)


def from_command(command: Command, kind: str = "download") -> Source:
    return Source(kind, command.start, command.text[:MAX_COMMAND])


class Ran(NamedTuple):
    """Una palabra que puede ser un archivo de esa carpeta."""
    folder: str
    word: str
    language: str = ""  # con qué se corre, si se sabe: ahí no importa cómo se llama. Vacío si solo se nombra


class Call(NamedTuple):
    """Una orden de npm o de los suyos, que corre un script de un package.json."""
    folder: str  # donde se busca
    package: str  # el nombre de uno de los del repositorio: «*» son todos, y «/» el de arriba
    words: Tuple[str, ...]


class Written(NamedTuple):
    """Un programa que está escrito en una orden: python -c "…"."""
    place: int
    language: str
    text: str


Has = Callable[[str], bool]


class Given(NamedTuple):
    """Un archivo que una función guarda o corre, y que dice quien la llama: «$1», «$2/a.sh»."""
    after: int  # el trabajo que iba
    path: str
    source: Optional[Source]  # lo que guarda. None si lo corre
    language: str = ""


class Function(NamedTuple):
    source: Optional[Source]
    takes: bool
    evals: bool
    given: Sequence[Given]


class Flow:
    """Las órdenes de un texto, y lo que se sabe después de cada una. `saved` son los archivos donde ya quedó algo, y `has`
    dice si el repositorio tiene uno. `work` es el mismo para todas las órdenes de un archivo."""

    def __init__(self, text: str, windows: str = "", saved: Optional[Dict[str, Source]] = None,
                 has: Optional[Has] = None, work: Optional[Work] = None,
                 functions: Optional[Dict[str, Function]] = None) -> None:
        self.text, self.windows, self.has, self.work = text, windows, has, work or Work()
        self.dangers: List[Source] = []  # lo que se ejecuta y se descargó, o estaba escondido
        self.programs: List[Written] = []
        self.running: Optional[List[Written]] = None  # los que ejecutan lo que descargan. None si no se miraron
        self.names: Dict[str, Source] = {}  # las variables que tienen lo que dio una orden
        self.values: Dict[str, str] = {}  # y las que tienen algo escrito ahí
        self.choices: Dict[str, List[Tuple[Optional[Source], str]]] = {}  # las de un `for`: todo lo que pueden tener
        # Los archivos y las carpetas donde quedó algo. Con «*/», solo por su nombre
        self.saved: Dict[str, Source] = dict(saved or {})
        self.folders: Set[str] = set()  # cuáles son una carpeta
        self.given: List[Given] = []  # los que tienen un «$1»
        self.opened: Dict[str, Source] = {}  # las carpetas donde se abrió un archivo comprimido, y no se sabe qué salió
        self.since: Set[str] = set()  # los programas que corrieron después
        self.used: Set[str] = set()  # todos los que corrieron
        self.told: Set[int] = set()  # dónde se descarga de un servidor que sale de lo que se está leyendo
        self.doubts: List[int] = []  # dónde parece que se ejecuta algo que se descarga, y no se sabe
        self.runs_saved = False  # si corre por su ruta un archivo que descargó el programa que da la orden
        self.aliases: Dict[str, str] = {}
        self.socket: Optional[Source] = None  # el de exec 3<>/dev/tcp/…
        self.functions: Dict[str, Function] = dict(functions or {})
        self.is_late = False  # si se usa una función que descarga antes de escribirla: main() { get | sh; }; get() { … }
        self.where = Folders()  # las carpetas en las que puede estar cada orden
        self.words: Dict[Ran, None] = {}
        self.calls: Dict[Call, None] = {}
        self.nesting: List[object] = []  # los textos que se están leyendo, uno dentro de otro, y lo que tienen sus variables
        self.is_whole = True  # si se miró todo
        # Si falló con un texto que nadie pensó, o si la segunda lectura no terminó. Lo que ya se vio, vale
        self.is_broken = False
        shell = Shell(text, self.look, self.work, windows=windows, folders=self.where)
        try:
            shell.read()
        except TooMuchWork:
            self.is_whole = False
        except Exception:
            self.is_whole, self.is_broken = False, True
        if functions is not None:
            return
        comments = [] if shell.is_strange and not windows else shell.comments
        self.doubts += places_in(text, comments, [one.text for one in self.dangers], self.as_run)
        if self.is_late and self.work.size > MAX_TWICE:
            self.is_whole, self.is_broken = False, self.is_broken or self.is_whole
        elif self.is_late:  # se lee otra vez, ya con todas. Cuál vale en cada lugar no se sabe
            again = type(self)(text, windows, saved, has, self.work, self.functions)
            seen = {one.place for one in self.dangers}
            self.doubts += [one.place for one in again.dangers if one.place not in seen] + again.doubts
            self.runs_saved = self.runs_saved or again.runs_saved
            self.is_broken = self.is_broken or self.is_whole and not again.is_whole
            self.is_whole = self.is_whole and again.is_whole

    def _do(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        """Lo que hace una orden, y lo que da. Está en commands.py."""
        raise NotImplementedError

    def _code(self, command: Command, language: str, word: Word, fed: Optional[Source]) -> None:
        """Un programa escrito en la orden. También está ahí."""
        raise NotImplementedError

    # --- Una orden ---

    def look(self, command: Command) -> None:
        self.work(ORDER)
        if command.header:
            self._header(command)
            return
        fed = self._fed(command)
        if command.is_group:
            if command.takes and fed and fed.kind != "stdin":  # done < <(curl …)
                for one in (fed, *self._lines(fed)):
                    self._run(command, one)
            if command.reads and fed and fed.kind in ("file", "hidden", "packed"):
                self._hide(command)
        else:
            words, assigned = self._assigned(command)
            if words:
                command.source = self._together(self._all_readings(command, words, fed))
                if not command.source and fed and fed.kind in NOT_SEEN:
                    command.source = fed  # la recibió, y no se sabe qué da: puede ser lo mismo
                if command.program not in ("cd", "pushd"):  # con «cd ..», la carpeta de arriba no es un archivo que corra
                    self._note(words)
                    self.since.add(command.program)
                    self.used.add(command.program)
            elif command.reads and not command.words:  # $(< archivo)
                command.source = fed
            if assigned:  # la de PowerShell: $a = iwr …
                self._name_it(assigned, command.source, self._said(self._joined(words)))
        if command.source:
            self.work(size_of(command.source))
        if command.name:
            made = Function(command.source, command.takes, command.evals, self._given_in(command))
            self.functions[command.name] = made
            if made.given or made.takes or made.evals or made.source and made.source.kind in NOT_SEEN:
                self.is_late = self.is_late or command.name in self.used
            if command.is_group:  # en a() b | c, de zsh, lo que da «b» sigue al «|»
                command.source = None
            command.takes = command.evals = False
        output = command.source or fed
        for word in (*command.words, *command.saves):
            for inner in word.inner:
                if inner.kind == ">(" and inner.takes:  # tee >(sh)
                    self._run(command, output)
        for word in command.saves:
            if word.text not in STDOUT_FILES:
                self._save(word.text, command.source)
                command.source = None

    def _hide(self, group: Command) -> None:
        """while read A; do curl "$A" | sh; done < a.txt: recién al final se sabe de dónde salió la dirección."""
        for number, one in enumerate(self.dangers):
            if one.place >= group.start and one.kind == "download" and one.place in self.told:
                self.dangers[number] = one._replace(kind="hidden")

    def _given_in(self, function: Command) -> List[Given]:
        """Lo que guarda o corre una función según lo que le dan. Un archivo que solo se llama «$1» es otro en otra función."""
        given: List[Given] = []
        while self.given and self.given[-1].after > function.before:
            given.append(self.given.pop())
            path = given[-1].path
            if IS_NAMED.search(path):
                self.saved.pop(path, None)
                self.saved.pop("*/" + path.rpartition("/")[2], None)
        return given[::-1]

    def _all_readings(self, command: Command, words: List[Word], fed: Optional[Source]) -> Iterator[Optional[Source]]:
        """Lo que da una orden con cada valor que pueden tener sus variables. Un `alias` vale en zsh, y no en bash."""
        used = {name for word in words if "$" in word.text for name in NAME.findall(word.text)} if self.choices else set()
        names = [name for name in self.choices if name in used]
        alias = self.aliases.pop(words[0].text, None)
        for count, values in enumerate(product(*(self.choices[name] for name in names))):
            if count == MAX_READINGS:
                raise TooMuchWork
            self.work(ORDER if count else 0)
            for name, value in zip(names, values):
                self._set(name, *value)
            yield self._do(command, words, fed)
        if alias is not None:
            self.aliases[words[0].text] = alias
            yield self._do(command, words, fed)

    def _unwrapped(self, command: Command, words: List[Word]) -> Tuple[List[Word], str, str]:
        """La orden sin lo que va delante del programa, el nombre del programa, y lo que `xargs` cambia por lo que recibe."""
        token = ""
        used: List[str] = []  # cada `alias` vale una vez: alias ls='ls -l'
        for _ in range(MAX_WRAPPERS):
            if not words:
                return [], "", ""
            first = WHOLE.fullmatch(words[0].text)
            value = self.values.get(first[1] or first[2], "") if first else ""
            text = words[0].text
            if " " in text and "$" not in text and not words[0].inner and not self._found(text):  # $(echo "sh -c")
                value = text
            if words[0].text in self.aliases and words[0].text not in used:
                used.append(words[0].text)
                value = self.aliases[words[0].text] + " "
            if " " in value:  # A="bash -c"
                if AS_TEXT.search(value) and words[0].text in self.aliases:
                    self._read_as_alias(command, value, words)
                    return [], "", ""
                words = [Word(one.strip("\"'"), words[0].start) for one in value.split()] + words[1:]
                if not words:
                    return [], "", ""
            name = self._name(words[0])
            if name in self.functions and self.functions[name].evals and len(words) > 1:
                words = words[1:]
                if len(words) == 1 and " " in words[0].text:
                    command.source = self._nested(command, words[0], command.fed, True)
                    return [], "", ""
                continue
            if name not in WRAPPERS:
                return words, name, token
            if self._is_downloaded(words[0]):
                self.doubts.append(command.start)
            at = 1
            skipped = name in ("timeout", "gtimeout", "script")  # lo primero no es el programa
            while at < len(words):
                text = words[at].text
                if name == "command" and text in ("-v", "-V"):
                    return [], "", ""
                if name == "env" and text[:2] == "-S":  # env -S "sh -c …"
                    rest = self._joined([words[at].after(2), *words[at + 1:]])
                    command.source = self._nested(command, rest, command.fed)
                    return [], "", ""
                if text[:1] == "-" and text != "-":
                    letters = [number for number, letter in enumerate(text) if letter in WRAPPERS[name]]
                    has_next = text in LONG_VALUES or text[:2] != "--" and bool(letters) and letters[0] == len(text) - 1
                    if name == "xargs" and text[:2] in ("-I", "-J"):
                        token = text[2:] or (words[at + 1].text if at + 1 < len(words) else "")
                    at += 1 + has_next
                elif ASSIGN.match(text) and name in WITH_VARIABLES:
                    self._load_first(command, words[at])
                    at += 1
                elif skipped:
                    skipped = False
                    at += 1
                else:
                    break
            token = token or ("\n" if name == "xargs" else "")
            words = words[at:]
        raise TooMuchWork

    def _joined(self, words: List[Word]) -> Word:
        """Varias palabras que se ejecutan como un solo texto."""
        raw = " ".join(word.raw or word.text for word in words) if any(word.raw for word in words) else ""
        inner = tuple(one for word in words for one in word.inner)
        return Word(" ".join(word.text for word in words), words[0].start, inner, raw)

    def _read_as_alias(self, command: Command, value: str, words: List[Word]) -> None:
        """La Terminal pone el texto de un `alias` antes de leer la orden: puede tener varias."""
        name = words[0].text
        self.aliases.pop(name)
        text = " ".join([value, *(word.text for word in words[1:])])
        command.source = self._nested(command, as_is(text, words[0].start), command.fed, True)
        self.aliases[name] = value

    def _name(self, word: Word) -> str:
        """El nombre de un programa, sin su carpeta ni su versión."""
        text = self._expand(word.text)
        inner = word.inner[0].source if len(word.inner) == 1 and text[:1] in "$`" and text[-1:] in ")`" else None
        text = inner.text.strip() if inner and inner.kind == "written" else text  # $(echo curl)
        found = QUERY.fullmatch(text)
        text = found[1] if found else text
        if text in ("$SHELL", "${SHELL}", "$BASH", "${BASH}"):
            return "sh"
        name = re.split(r"[/\\]", text[-200:])[-1].casefold()
        name = name[:-4] if name.endswith((".exe", ".cmd")) else name
        version = VERSION.fullmatch(name)
        if any(one in name for one in "?*[") and len(name) < 50 and ANY_LETTER.sub("", name) == "":
            pattern = ANY_LETTER.findall(name)
            name = next((one for one in PROGRAMS if _fits(one, pattern)), name) if any(map(str.isalnum, pattern)) else name
        return version[1] if version else name

    # --- Las variables ---

    def _expand(self, text: str) -> str:
        if "$" not in text:
            return text
        if self.values:  # antes de juntarlas: mil veces una de 2.000 letras no cabe en ningún lado
            self.work(sum(len(self.values.get(found[1] or found[2] or found[3], "")) for found in VALUE.finditer(text)))
        # De una sola vez: lo que tiene una variable no se vuelve a cambiar
        text = VALUE.sub(lambda found: self.values.get(
            found[1] or found[2] or found[3], found[4] if found[3] else found[0]), text)
        self.work(len(text))
        return text

    def as_run(self, text: str) -> str:
        """Un texto del archivo, con lo que tienen sus variables al final."""
        with suppress(TooMuchWork):  # ya se dijo
            return self._expand(text)
        return text

    def _said(self, word: Word) -> str:
        """El texto de una palabra, con sus variables."""
        text = self._expand(word.raw or word.text)
        self.work(len(text))
        return text.replace(LITERAL, "$")

    def _together(self, sources: Iterable[Optional[Source]]) -> Optional[Source]:
        return together([one for one in sources if one], self.work)

    def _assigned(self, command: Command) -> Tuple[List[Word], str]:
        """Anota las variables, y da el resto de la orden. También el nombre, si lo que da la orden va a una."""
        words = command.words
        if len(words) > 2 and words[0].text[:1] == "$" and words[1].text in ("=", "+="):
            return words[2:], words[0].text[1:]
        is_all = bool(words) and words[0].text in DECLARES
        for number, word in enumerate(words):
            found = ASSIGN.match(word.text)
            if found:
                source, text = self._given_by(word), self._said(word.after(found.end()))
                # En «https://a.ex/$(cat VERSION)» y en «$A/$(cat VERSION)», el archivo no dice a dónde va
                is_part = source and (IN_SIGHT.match(text) or source.kind == "file" and text[:2] != "$(" and text[:1] != "`")
                source = from_command(command, "hidden") if is_spelled_in(command) else None if is_part else source
                self._name_it(found[1], source, text)
                self._load_first(command, word)
            elif not is_all:
                return words[number:], ""
        return [], ""

    def _load_first(self, command: Command, word: Word) -> None:
        """NODE_OPTIONS="--require ./a.js" y BASH_ENV=./a.sh: se carga antes que el programa."""
        name, _, value = word.text.partition("=")
        if name == "BASH_ENV" and value:
            self._run_script(command, word.after(len(name) + 1), None)
        elif name in LOADERS and value:
            self._nested(command, Word(f"{LOADERS[name]} {value}", word.start), None)

    def _all_given_by(self, word: Word) -> Iterator[Source]:
        """Lo que hay en cada parte de una palabra, si lo dio una orden."""
        yield from (inner.source for inner in word.inner if inner.source and inner.kind != ">(")
        text = word.raw or word.text
        for found in VARIABLE.finditer(text) if "$" in text else ():
            if (found[1] or found[2]) in self.names:
                yield self.names[found[1] or found[2]]

    def _given_by(self, word: Word) -> Optional[Source]:
        return next(self._all_given_by(word), None)

    def _name_it(self, name: str, source: Optional[Source], text: str) -> None:
        self.choices.pop(name, None)
        self._set(name, source, text)

    def _set(self, name: str, source: Optional[Source], text: str) -> None:
        self.names.pop(name, None)
        self.values.pop(name, None)
        if source:
            self.names[name] = source
        elif len(text) <= MAX_VALUE:
            self.values[name] = text
        else:
            self.names[name] = Source("written", 0, text)

    def _header(self, command: Command) -> None:
        """for a in …"""
        texts = [word.text for word in command.words]
        at = texts.index("in") if command.header == "for" and "in" in texts else 0
        values: List[Tuple[Optional[Source], str]] = []
        for word in command.words[at + 1:] if at else ():
            text, whole = self._said(word), self._whole(word)
            values.append((self._given_by(word), text))
            if WHOLE.fullmatch(word.text):  # la Terminal separa lo que hay en «$A»
                given = whole.text if whole and whole.kind == "written" else text
                self.work(len(given))
                values += [(None, one) for one in given.split(None, MAX_READINGS)[:MAX_READINGS] if one != text]
            if len(values) > MAX_READINGS:  # con más, no se miran si la orden los usa
                break
        self.work(NOTE * len(values))
        for name in texts[:at]:
            self._name_it(name, *(values[0] if values else (None, "")))
            if len(values) > 1:
                self.choices[name] = values

    def _whole(self, word: Word) -> Optional[Source]:
        """Lo que da una palabra que es toda una variable, o que empieza con otra orden. None si está escrita."""
        found = WHOLE.fullmatch(word.raw or word.text)
        if found:
            name = found[1] or found[2]
            return STDIN if name == "STDIN" else self.names.get(name)
        if word.inner and word.text.startswith(("$(", "`", "<(", "(", "=(")):
            return word.inner[0].source
        return None

    def _fed(self, command: Command) -> Optional[Source]:
        """Lo que recibe una orden."""
        fed = command.fed
        for word in command.reads:
            if SOCKET.match(word.text):
                fed = self.socket = from_command(command)
            elif word.text[:1] == "&":
                fed = self.socket if word.text != "&0" and self.socket else fed
            elif word.text not in STDIN_FILES:
                fed = self._whole(word) or self._found(word.text) or self._file(word)
        for word in command.given:
            fed = self._whole(word) or Source("written", word.start, self._said(word))
        if command.reads:
            self._note(command.reads)
        return fed

    # --- Lo que se ejecuta ---

    def _danger(self, source: Source) -> None:
        if len(self.dangers) == MAX_DANGERS:
            raise TooMuchWork
        self.dangers.append(source)

    def _run(self, command: Command, source: Optional[Source], language: str = "") -> Optional[Source]:
        """La orden ejecuta eso: otras órdenes o, si se dice cuál, un programa en ese lenguaje. Lo que da también puede llegar
        a otra: echo "curl …" | sh | sh"""
        return self._together([self._run_one(command, one, language) for one in (*(source.more if source else ()), source)])

    def _lines(self, source: Optional[Source]) -> List[Source]:
        """Las líneas que importan de un texto escrito ahí, por si se ejecuta una por una: «while read a; do eval "$a"; done».
        Así, una comilla que no cierra solo rompe la suya."""
        if not source or source.kind != "written":
            return []
        self.work(len(source.text))
        lines = [one for one in source.text.split("\n") if DOWNLOAD.search(one) or DECODE.search(one)]
        self.work(ORDER * len(lines))  # cada una ocupa mucho más que sus letras
        return [Source("written", source.place, one) for one in lines]

    def _run_one(self, command: Command, source: Optional[Source], language: str) -> Optional[Source]:
        if source and source.kind == "stdin":
            command.takes = True
        elif source and source.kind == "moved":
            self.doubts.append(command.start)
        elif source and source.kind == "file":
            self._note_one("", source.text, language or "sh")
        elif source and source.kind == "written":
            named = OTHER_SHEBANG.match(source.text)
            language = language or (named[1] if named else "")
            if language:
                self._code(command, language, as_is(source.text, source.place), None)
            else:
                return self._nested(command, as_is(source.text, source.place), None)
        elif source:
            self._danger(source)
        return None

    def _nested(self, command: Command, word: Word, fed: Optional[Source], is_here: bool = False) -> Optional[Source]:
        """Un texto que se ejecuta como otra orden. `is_here` si corre en esta misma Terminal."""
        text = self._said(word)
        names = [found[1] or found[2] for found in VARIABLE.finditer(text)] if "$" in text else []
        one = (text, [(self.values.get(name), self.names.get(name)) for name in names])
        if one in self.nesting:  # leerlo otra vez no dice nada nuevo
            return None
        self.nesting.append(one)
        self.work(AGAIN * len(text))
        if len(self.nesting) > MAX_NESTED:
            raise TooMuchWork
        dangers, now = len(self.dangers), self.where.now
        level = Shell(text, self.look, self.work, fed, word.start, self.windows, self.where).read()
        self.nesting.pop()
        self.where.now, self.where.failed = self.where.now if is_here else now, None
        # eval "export $(curl …)": lo que se descarga puede tener un «;»
        if len(self.dangers) == dangers and any(one.kind in NOT_SEEN for one in self._all_given_by(word)):
            self.doubts.append(command.start)
        command.takes |= level.takes
        command.evals |= level.evals
        return self._together(level.sources)

    def _run_first(self, command: Command, word: Word, fed: Optional[Source]) -> None:
        """La primera palabra de una orden: un programa, o el texto que se ejecuta."""
        found = WHOLE.fullmatch(word.text)
        if found and GIVEN.fullmatch(found[1] or found[2]):
            command.evals = True
        elif found or word.inner and word.text[-1:] in (")", "`"):
            self._run(command, self._whole(word))
        # «rm» se busca en las carpetas del sistema, y no en la que se descargó
        if found or word.inner or "/" in self._expand(word.text) or "*/" + word.text in self.saved:
            self._run_file(command, word, fed)

    def _run_file(self, command: Command, word: Word, fed: Optional[Source], language: str = "",
                  is_script: bool = False) -> Optional[Source]:
        if word.inner and word.text.startswith(("<(", "$(", "`", "=(")):
            return self._run(command, word.inner[0].source, language)
        if word.text in STDIN_FILES:
            return self._run(command, fed, language)
        source = self._found(word.text)
        # Un programa que se descarga y se prueba es normal al instalar: miles de paquetes lo hacen. Eso queda en `runs_saved`
        if source and (source.kind != "saved" or language or is_script):
            return self._run(command, source, language)
        if not source and (language or is_script or "/" in word.text):
            if self._may_be_saved(word.text):
                self.doubts.append(command.start)
            elif self.opened:
                self._run_opened(command, self._at_opened(self._expand(word.text)))
        return None

    def _run_script(self, command: Command, word: Word, fed: Optional[Source], language: str = "") -> Optional[Source]:
        """Un archivo que corre una Terminal, o un programa si se dice en qué lenguaje."""
        is_known = word.inner or word.text in STDIN_FILES or self._found(word.text)
        given = self._run_file(command, word, fed, language, True)
        if is_known:
            return given
        path = self._at(self._expand(word.text))
        self.given += [Given(self.work.size, path, None, language)] if IS_GIVEN.search(path) and self._fits(path) else []
        return self._run(command, self._file(word), language)

    def _opened_from(self, path: str) -> Optional[Source]:
        """El archivo comprimido del que puede haber salido."""
        parts = path.split("/")
        if path[:1] in ("/", "~", "$", "%", "`") or parts[0] == "..":
            return None
        folders = ("/".join(parts[:size]) or "." for size in range(min(len(parts), MAX_PARTS)))
        return next((self.opened[one] for one in folders if one in self.opened), None)

    def _came_from(self, path: str) -> Optional[Source]:
        """Lo mismo, si no es algo que el proyecto ya se pudo hacer."""
        return None if MADE.intersection(path.split("/")) and MAKERS & self.since else self._opened_from(path)

    def _is_downloaded(self, word: Word) -> bool:
        """./b/node: corre el archivo que se descargó, aunque se llame como un programa que se conoce."""
        text = self._expand(word.text) if self.saved or self.opened else ""
        if "/" not in text:
            return self.saved.get("*/" + text, STDIN).kind == "moved"
        found = self._found(word.text) or (None if MAKERS & self.since else self._opened_from(self._at_opened(text)))
        return bool(found) and found.kind in (*NOT_SEEN, "moved")

    def _run_opened(self, command: Command, path: str) -> None:
        """Un archivo que puede haber salido de uno comprimido. Es seguro si se corre apenas se abre, «curl … | tar xz && sh a»,
        y el repositorio no tiene uno que se llame igual."""
        parts = path.split("/")
        source = self._came_from(path)
        if source:
            is_new = self.since <= QUICK and not OLDER.intersection(parts)
            if is_new and self.has and not self.has(path) and parts[-1] != ".env":
                self._danger(source)
            else:
                self.doubts.append(command.start)
        if path[:1] not in ("/", "~"):
            self.since.add("make")  # un archivo del proyecto también las puede hacer

    # --- Los archivos ---

    def _at(self, text: str) -> str:
        """Una ruta, desde la carpeta en la que está la orden."""
        return self._all_at(text)[0]

    def _all_at(self, text: str, is_sure: bool = True) -> List[str]:
        """Lo mismo, desde todas en las que puede estar."""
        if text[:1] in ("/", "$", "~", "%", "`"):
            return [normpath(text)]
        folders = [one.folder for one in self.where.now if one.is_sure or not is_sure] or [""]
        self.work(len(folders) * (NOTE + len(text)) if len(folders) > 1 else 0)
        return [normpath(join(one, text)) for one in folders]

    def _at_opened(self, text: str) -> str:
        """De esas, la de un archivo que pudo salir de uno comprimido."""
        paths = self._all_at(text)
        return next((one for one in paths if self._opened_from(one)), paths[0])

    @staticmethod
    def _fits(path: str) -> bool:
        """Si un sistema puede abrir esa ruta. No se sabe si solo es muy larga por sus variables, que pueden estar vacías."""
        if len(path) > MAX_PATH >= len(VARIABLE.sub("", path)):
            raise TooMuchWork
        return len(path) <= MAX_PATH

    def _save(self, text: str, source: Optional[Source], is_folder: bool = False) -> None:
        path = self._at(self._expand(text))
        self.work(len(path))
        name = path.rpartition("/")[2]
        if source and (is_folder or name not in NOT_A_FILE) and self._fits(path):
            paths = self._all_at(self._expand(text), False) if is_folder else [path, "*/" + name]
            self.saved.update(dict.fromkeys(paths, source))
            self.folders.update(paths if is_folder else ())
            self.given += [Given(self.work.size, path, source)] if IS_GIVEN.search(path) else []
            if STARTUP.search(path) or source.kind != "written" and AT_START.search(path):
                self._run(Command(source.place, None), source)

    def _found(self, text: str) -> Optional[Source]:
        """Lo que quedó en esa ruta, o en una de sus carpetas."""
        if not self.saved or not self._fits(text):
            return None
        return next(filter(None, map(self._found_at, self._all_at(self._expand(text)))), None)

    def _found_at(self, path: str) -> Optional[Source]:
        found = self.saved.get(path) or self.saved.get("*/" + path.rpartition("/")[2])
        parts = path.split("/")
        if len(parts) > MAX_PARTS and not found:
            raise TooMuchWork
        return found or next(filter(None, (self.saved.get("/".join(parts[:size])) for size in range(1, len(parts)))), None)

    def _may_be_saved(self, text: str) -> bool:
        """Si ese archivo puede ser de lo que se clonó o se abrió, porque no se sabe bien en qué carpeta está la orden."""
        text = self._expand(text)
        if not self.folders or text[:1] in ("/", "$", "~", "%", "`"):
            return False
        paths = self._all_at(text, False)
        return any(map(self._found_at, paths)) or self.where.is_lost and not (self.has and any(map(self.has, paths)))

    def _file(self, word: Word) -> Optional[Source]:
        """Un archivo que ya estaba: quizás uno del repositorio."""
        if word.inner or len(word.text) > MAX_PATH:
            return None
        return Source("file", word.start, self._at(self._expand(word.text)))

    def _note(self, words: Sequence[Word]) -> None:
        """Las palabras que pueden ser un archivo."""
        for word in words:
            text = self._expand(word.text)
            for one in (text[:MAX_PATH], *(found[0] for found in WORD.finditer(text))):
                for folder in dict.fromkeys(self._all_at(".")):
                    self._note_one("" if folder == "." else folder, one)

    def _note_one(self, folder: str, text: str, language: str = "") -> None:
        one = Ran(folder, text, language)
        if one not in self.words:
            self.work(NOTE + len(text))
            self.words[one] = None
