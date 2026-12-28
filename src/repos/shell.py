"""Lee un texto de la Terminal una vez, de izquierda a derecha, y lo separa en órdenes.

El texto lo pudo escribir un atacante, y nada se corre. No es una Terminal completa: aquí se resuelve lo que cambia cómo se ve
una orden y no lo que hace (comillas, comentarios, espacios, líneas que siguen en la otra) y cuál le pasa su resultado a cuál.
Lo que no se entiende queda como un texto, y nunca hace perder lo que sigue. Lo que hace cada orden lo sigue flow.py, y debajo
de todo esto está la red de net.py.

Bash y zsh leen distinto algunos textos. Donde no se sabe cuál de los dos es, o algo no cierra, `is_strange` lo dice, y entonces
no se sabe dónde hay un comentario.
"""
import os
import re
import sys
from itertools import groupby
from typing import Callable, Dict, List, NamedTuple, Optional, Pattern, Tuple

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE]

from domains import TooMuchWork  # noqa: E402
from folders import Folders, Turn  # noqa: E402

MAX_DEPTH = 100  # órdenes, una dentro de otra
MAX_INNER = 20  # de esas, las que van en una palabra: cada una guarda el texto de las de adentro
MAX_WORK = 20_000_000
ORDER = 100  # lo que cuesta una orden, en letras
AGAIN = 4  # y lo que cuesta cada letra que se lee otra vez


class Source(NamedTuple):
    """De dónde sale lo que da una orden."""
    # "download", "hidden" (se descifró, o se descarga de una dirección que estaba escondida), "packed" (comprimido, en un
    # archivo que ya estaba), "written" (está escrito ahí), "file" (un archivo que ya estaba), "saved" (lo descargó el programa
    # que da la orden), "moved" (vino en un archivo comprimido, y se movió) o "stdin" (lo que le den)
    kind: str
    place: int
    text: str  # la orden que lo da, lo que está escrito, o la ruta de un archivo que ya estaba
    more: Tuple["Source", ...] = ()  # lo demás, si lo dan varias órdenes


NOT_SEEN = ("download", "hidden", "packed")  # lo que nadie puede leer antes de que corra
LITERAL = "\ue000"
STDIN = Source("stdin", 0, "")


class Work:
    """Cuenta las letras que se leen otra vez, se arman, se juntan, se guardan o pasan de una orden a otra en todo un archivo.
    Siempre antes de hacerlo: con pocas líneas, un texto puede ocupar toda la memoria."""

    def __init__(self) -> None:
        self.size = 0

    def __call__(self, size: int) -> None:
        self.size += size
        if self.is_over:
            raise TooMuchWork

    @property
    def is_over(self) -> bool:
        return self.size > MAX_WORK


def together(sources: List[Source], work: Work) -> Optional[Source]:
    """Lo que dan varias órdenes, una después de otra. Lo que está escrito es un solo texto."""
    if len(sources) < 2:
        return sources[0] if sources else None
    work(sum(size_of(one) for one in sources))  # antes: con dos «cat a a > a», cuatro veces lo que había
    parts: List[Source] = []
    for is_written, them in groupby(sources, lambda one: one.kind == "written" and not one.more):
        group = list(them)
        parts += [Source("written", group[0].place, "".join(one.text for one in group))] if is_written else group
    first = next((one for one in parts if one.kind in (*NOT_SEEN, "saved")), parts[0])
    return first if len(parts) == 1 else first._replace(more=(*first.more, *(one for one in parts if one is not first)))


def size_of(source: Source) -> int:
    """Cuánto ocupa, en letras."""
    return len(source.text) + 24 * len(source.more)


class Inner(NamedTuple):
    """Una orden adentro de una palabra: $(…), `…`, <(…) o >(…)."""
    kind: str
    source: Optional[Source]
    takes: bool


class Word(NamedTuple):
    text: str  # sin comillas ni «\\». Lo que va en $(…) y ${…} queda como estaba
    start: int
    inner: Tuple[Inner, ...] = ()
    raw: str = ""  # si tiene un «$» que es solo una letra, '$A': el mismo texto, con LITERAL en su lugar

    def after(self, size: int) -> "Word":
        """Lo que sigue a esas letras."""
        return self._replace(text=self.text[size:], raw=self.raw[size:])


def as_is(text: str, place: int) -> Word:
    """Un texto que ya es el que se ejecuta: ninguna de sus variables es de la orden que lo da."""
    return Word(text, place, (), text.replace("$", LITERAL) if "$" in text else "")


class Command:
    """Una orden, o un grupo de ellas: (…), {…}, un `while` o una función. Lo último lo completa quien la mira."""
    __slots__ = ("start", "end", "before", "text", "words", "saves", "reads", "given", "fed", "header", "is_group", "name",
                 "is_redirected", "program", "is_known", "source", "takes", "evals")

    def __init__(self, start: int, fed: Optional[Source]) -> None:
        self.start, self.end, self.text = start, start, ""
        self.before = 0  # el trabajo que iba cuando empezó. En un texto que se ejecuta, todas tienen el mismo lugar
        self.words: List[Word] = []
        self.saves: List[Word] = []  # > archivo
        self.reads: List[Word] = []  # < archivo
        self.given: List[Word] = []  # <<< texto, y <<FIN
        self.fed = fed  # lo que recibe
        self.header = ""  # si es lo que sigue a `for` o a `case`
        self.is_group = False
        self.name = ""  # de una función
        self.is_redirected = False  # después de un «>», para bash «if» y «{» son una palabra como cualquiera
        self.program = ""  # cómo se llama, si se conoce
        self.is_known = True  # si no, ya se miró como un archivo que corre
        self.source: Optional[Source] = None  # lo que da
        self.takes = False  # si ejecuta lo que reciba
        self.evals = False  # si ejecuta lo que le digan: "$@"


class Level:
    """Lo que se está leyendo en cada nivel: una orden y, de ella, una palabra."""
    __slots__ = ("kind", "start", "command", "pieces", "word_start", "inner", "is_bare", "quotes", "target", "fed", "is_piped",
                 "piped", "is_skipped", "is_opened", "is_braced", "parens", "name", "sources", "takes", "evals", "line", "next",
                 "broken", "listed", "turn")

    def __init__(self, kind: str, start: int, fed: Optional[Source], turn: Turn) -> None:
        self.kind, self.start, self.fed, self.turn = kind, start, fed, turn
        self.command: Optional[Command] = None
        self.pieces: Optional[List[str]] = None  # None si no hay una palabra empezada
        self.word_start = start
        self.inner: List[Inner] = []
        self.is_bare = True  # sin comillas: «if» es de la Terminal, y «"if"» no
        self.quotes: List[str] = []
        self.target = ""  # el «>» que espera su archivo
        self.is_piped, self.piped = False, None
        self.is_skipped = False  # lo que no se corre: los casos de un `case`, y una lista
        self.is_opened, self.parens = False, 0  # de un caso: si empezó con «(», y los otros que tiene
        self.is_braced = False  # case a { … }, de zsh
        self.name = ""
        self.sources: List[Source] = []  # lo que dan sus órdenes
        self.takes = self.evals = False
        # El final de la línea que tiene un «<<FIN», dónde sigue, y dónde empieza la segunda si unas comillas la hacen de varias
        self.line, self.next, self.broken = -1, 0, 0
        self.listed: List[Word] = []  # lo que tiene A=(b c)


INSIDE = r"|(?P<number>\$?\(\()|(?P<inner>[$<>]\()|(?P<brace>\$\{)|(?P<tick>`)"
IN_QUOTES = INSIDE.replace("[$<>]", r"\$").replace(r"\$?\(", r"\$\(")
OTHER = r"|(?P<other>.)"
# Para la Terminal, un espacio es solo uno de estos dos. Con otro, «a# ; b» no tiene un comentario
BLANK = r"[ \t]"
TOKENS = {quote: re.compile(pattern, re.S) for quote, pattern in {
    "": r"(?P<plain>[^ \t\r\n\\'\"$`<>()|;&{}#]+)" rf"|(?P<space>{BLANK}+|\\\n|\r(?=\n|\Z))" r"|(?P<line>\n)|(?P<escape>\\.)"
        r"|(?P<single>'[^']*')|(?P<quote>\$?\"|\$')" + INSIDE + rf"|(?P<empty>\({BLANK}*\))"
        r"|(?P<redirect>&>>?|<<<|<<-?|<>|[<>]&|>>|>\||[<>])|(?P<pipe>\|&?(?!\|))|(?P<end>&&|\|\||;;&|;;|;&|;\|(?!\|)|[;&])"
        r"|(?P<open>\()|(?P<close>\))|(?P<curly>[{}])|(?P<comment>#)" + OTHER,
    '"': r"(?P<plain>[^\"\\$`]+)|(?P<escape>\\.)|(?P<shut>\")" + IN_QUOTES + OTHER,
    "${": r"(?P<plain>[^\"'\\$`}]+)|(?P<escape>\\.)|(?P<shut>\})|(?P<single>'[^']*')|(?P<quote>\"|\$')" + IN_QUOTES + OTHER,
    '"${': r"(?P<plain>[^\"\\$`}]+)|(?P<escape>\\.)|(?P<shut>\})|(?P<quote>\")" + IN_QUOTES + OTHER,
    "$'": r"(?P<plain>[^'\\]+)|(?P<escape>\\.)|(?P<shut>')" + OTHER,
    "<<": r"(?P<plain>[^\\$`]+)|(?P<escape>\\.)" + IN_QUOTES + OTHER,
}.items()}
# En Windows cualquier espacio separa, y en un .bat ninguna comilla pasa de su línea
SPACED = re.compile(TOKENS[""].pattern.replace(r"[^ \t\r\n", r"[^\s").replace(BLANK, r"[^\S\n]"), re.S)
OF_WINDOWS = {"": TOKENS, "ps1": {**TOKENS, "": re.compile(r"(?P<block><#)|" + SPACED.pattern, re.S)},
              "bat": {**TOKENS, "": re.compile(SPACED.pattern.replace("'[^']*'", r"'[^'\n]*'"), re.S)}}
TICKED = re.compile(r"[^`\\]*(?:\\.[^`\\]*)*`", re.S)  # hasta el que cierra: ahí adentro una comilla no lo esconde
IN_NUMBER = re.compile(r"\\.|'[^']*'|\"[^\"\\]*(?:\\.[^\"\\]*)*\"|`[^`\\]*(?:\\.[^`\\]*)*`|[()]", re.S)
IN_NUMBER_OF_ZSH = re.compile(r"\\.|[()]", re.S)
PLAIN_LINE = re.compile(r"[^\n'\"`\\#()$<>]*\n")
SPLIT = {"$(", "${", "$'", '$"', "<<", "<(", "<&", "<>", ">>", ">(", ">&", ">|", "||", "|&", "&&", "&>", ";;", ";&", "(("}
IN_WORD = {"$(", "<(", ">(", "(", "=("}  # los niveles que son parte de una palabra. «(» es de PowerShell: iex (…)
OPENS = {"if", "while", "until", "for", "select", "case"}
CLOSES = {"fi", "done", "esac"}
PASSES = {"then", "do", "else", "elif", "!", "time", "coproc"}
RESERVED = {"{", "function", *OPENS, *PASSES}
AFTER_GROUP = {"then", "do", "else", "elif", *CLOSES}  # (a) then: no hace falta un «;»
BRACES = {"${", '"${'}
LETTERS = {"n": "\n", "t": "\t", "r": "\r", "e": "\x1b", "E": "\x1b", "a": "\a", "b": "\b", "f": "\f", "v": "\v"}
AS_NUMBER = re.compile(r"\\(?:x([0-9a-fA-F]{1,2})|u([0-9a-fA-F]{1,4})|([0-7]{1,3}))")
NUMBER = "((…))"  # la orden que solo hace una cuenta


def _as_letter(found: "re.Match[str]") -> str:
    return chr(int(found[1] or found[2], 16) if found[1] or found[2] else int(found[3], 8) & 255)


def _nothing(_: Command) -> None:
    pass


class Shell:
    """La lectura de un texto. `look` recibe cada orden cuando termina, después de las que tiene adentro. `place` es el lugar en
    el archivo, si el texto no está ahí tal cual. Puede terminar con `TooMuchWork`."""

    def __init__(self, text: str, look: Callable[[Command], None], work: Work, fed: Optional[Source] = STDIN,
                 place: Optional[int] = None, windows: str = "", folders: Optional[Folders] = None) -> None:
        self.text, self.look, self.work, self.fixed, self.windows = text, look, work, place, windows
        self.comments: List[Tuple[int, int]] = []  # dónde empieza y dónde termina cada uno
        self.folders = folders or Folders()  # dónde está cada orden
        self.levels = [Level("", 0, fed, Turn(self.folders.now))]
        self.inners = 0
        self.base = 0  # dónde empieza este texto en el archivo
        self.at = 0
        self.bodies: Dict[int, int] = {}  # el final de cada línea que tiene un «<<FIN», y dónde sigue
        self.is_strange = False
        self.goal = -1  # si solo se busca dónde termina una línea: la de ese nivel

    def read(self, quote: str = "") -> Level:
        """Todo el texto. Con «<<», es uno que solo puede tener $(…) adentro."""
        level, size = self.levels[0], len(self.text)
        if quote:
            level.quotes.append(quote)
            level.pieces = []
        while self.at < size:
            self._step()
        if not quote and not self.levels[-1].quotes:
            self._finish(self.levels[-1])  # lo último puede ser el «fi» que cierra
        self.is_strange |= len(self.levels) > 1 or len(level.quotes) > bool(quote)
        while len(self.levels) > 1:
            self._pop(size)
        if not quote:
            self._finish(level)
        return level

    def _step(self) -> None:
        level = self.levels[-1]
        found = OF_WINDOWS[self.windows][level.quotes[-1] if level.quotes else ""].match(self.text, self.at)
        assert found
        start, self.at = self.at, found.end()
        getattr(self, "_" + str(found.lastgroup))(level, found[0], start)

    def _inside(self, start: int, end: int, fed: Optional[Source], quote: str = "", text: Optional[str] = None) -> Level:
        """Lee aparte un pedazo de este texto, o `text`, si ahí está escrito de otra forma."""
        self._check(1)
        now = self.folders.now
        reading = Shell(self.text[start:end] if text is None else text, self.look, self.work, fed,
                        self.fixed if text is None else self._place(start), self.windows, self.folders)
        if text is None:
            reading.base, reading.comments = self.base + start, self.comments
        reading.inners = self.inners + 1
        level = reading.read(quote)
        self.folders.now, self.folders.failed = now, None  # corre en otra Terminal
        self.is_strange |= reading.is_strange
        return level

    # --- Las palabras ---

    def _add(self, level: Level, text: str, start: int, is_bare: bool = False) -> None:
        if level.pieces is None:
            level.pieces, level.word_start, level.is_bare = [], start, True
        level.pieces.append(text)
        level.is_bare = level.is_bare and is_bare

    def _plain(self, level: Level, text: str, start: int) -> None:
        if not level.quotes:
            self._add(level, text, start, True)
            return
        self._add(level, text.replace("$", LITERAL) if level.quotes[-1] == "$'" else text, start)
        if self.windows == "bat" and "\n" in text:  # ahí ninguna comilla pasa de su línea
            level.quotes.clear()
            self.at = start + text.index("\n")

    def _other(self, level: Level, text: str, start: int) -> None:
        self._add(level, text, start, text == "$")

    def _escape(self, level: Level, text: str, start: int) -> None:
        quote = level.quotes[-1] if level.quotes else ""
        if text[1] == "\n" and quote != "$'":
            self._joined(start)
        elif quote == "$'":
            number = AS_NUMBER.match(self.text, start)
            self.at = number.end() if number else self.at
            letter = _as_letter(number) if number else LETTERS.get(text[1], text[1])
            self._add(level, LITERAL if letter == "$" else letter, start)
        else:
            is_alone = not quote or quote != "${" and (text[1] in "$`\\" or text[1] == '"' and quote != "<<")
            self._add(level, text if not is_alone else LITERAL if text[1] == "$" else text[1], start)

    def _joined(self, start: int) -> None:
        """La Terminal une las dos líneas antes de leer nada: «$\\», y en la otra «(», es un $(…)"""
        self.is_strange |= self.text[max(0, start - 1):start] + self.text[start + 2:start + 3] in SPLIT

    def _single(self, level: Level, text: str, start: int) -> None:
        self._add(level, text if level.quotes else text[1:-1].replace("$", LITERAL), start)

    def _quote(self, level: Level, text: str, start: int) -> None:
        self._add(level, text if level.quotes else "", start)
        level.quotes.append("$'" if text == "$'" else '"')

    def _brace(self, level: Level, text: str, start: int) -> None:
        self._add(level, text, start, True)
        is_quoted = bool(level.quotes) and level.quotes[-1] != "${"
        level.quotes.append('"${' if is_quoted else "${")  # entre comillas dobles, una simple es una letra
        self._check()

    def _shut(self, level: Level, text: str, start: int) -> None:
        quote = level.quotes.pop()
        is_kept = quote in BRACES or bool(level.quotes) and level.quotes[-1] in BRACES
        self._add(level, text if is_kept else "", start)

    def _space(self, level: Level, text: str, start: int) -> None:
        if text[0] == "\\":
            self._joined(start)
        else:
            self._word(level)

    def _comment(self, level: Level, text: str, start: int) -> None:
        before = self.text[start - 1:start]
        # Para zsh, en (#i)a y en (a|#b) es una letra. Para bash, a veces
        is_pattern = level.kind == "(" and not self.windows or level.is_skipped and (level.is_opened or level.parens > 0)
        self.is_strange |= is_pattern or before == "|"
        if level.pieces is None and self.windows != "bat" and not (is_pattern and before in ("(", "|")):
            end = self.text.find("\n", start)
            self.at = len(self.text) if end < 0 else end
            self.comments.append((self.base + start, self.base + self.at))
        else:
            self._add(level, text, start, True)

    def _block(self, level: Level, text: str, start: int) -> None:
        """Un comentario de PowerShell: <# … #>"""
        self._word(level)
        end = self.text.find("#>", self.at)
        if end < 0:
            self._lose(start)
        else:
            self.at = end + 2
            self.comments.append((self.base + start, self.base + self.at))

    def _word(self, level: Level) -> None:
        """Termina la palabra."""
        if level.pieces is None:
            return
        raw = "".join(level.pieces)
        word = Word(raw.replace(LITERAL, "$"), self._place(level.word_start), tuple(level.inner), raw if LITERAL in raw else "")
        is_bare, level.pieces, level.inner = level.is_bare, None, []
        command = self._command(level, level.word_start)
        if level.target:
            self._redirected(level, command, word, is_bare)
            return
        if is_bare and word.text in AFTER_GROUP and not level.is_skipped and self._is_compound(command):
            self._finish(level)  # (a) then …
            level = self.levels[-1]
            command = self._command(level, level.word_start)
        is_first = not command.words and not command.is_group
        if is_bare and is_first and command.is_redirected:  # y para zsh no
            self.is_strange |= word.text in RESERVED
        elif is_bare and is_first and self._is_reserved(level, command, word.text):
            return
        command.words.append(word)
        if len(command.words) == 2 and command.words[0].text == "repeat":  # repeat 2 echo a, de zsh
            command.words.clear()
        if command.header == "case" and is_bare and word.text == "in" and len(command.words) > 1:
            self._finish(level)
            level.is_skipped = True

    @staticmethod
    def _is_compound(command: Command) -> bool:
        return command.is_group or bool(command.words) and command.words[-1].text in ("]]", NUMBER)

    def _is_reserved(self, level: Level, command: Command, text: str) -> bool:
        """Las palabras de la propia Terminal, que van donde va una orden."""
        if level.name == "function":
            level.name = text
        elif text == "esac" and level.kind == "case" and not (level.is_opened or command.header) or (
                text in CLOSES and text != "esac" and level.kind in OPENS and level.kind != "case"):
            self.is_strange |= (text == "fi") != (level.kind == "if")
            level.command = None
            self._pop(self.at)
        elif level.is_skipped or command.header:
            return False
        elif text in OPENS:
            inner = self._group(level, text, command.start)
            if text in ("for", "select", "case"):
                inner.command = Command(command.start, None)
                inner.command.header = "for" if text == "select" else text
        elif text == "function":
            level.name = text
        elif text not in PASSES:
            self.is_strange |= text in CLOSES
            return False
        else:
            self.folders.word(level.turn, level.kind, text)
        return True

    def _place(self, start: int) -> int:
        return self.base + start if self.fixed is None else self.fixed

    # --- Las órdenes ---

    def _command(self, level: Level, start: int) -> Command:
        if level.command is None:
            level.command = Command(start, level.piped if level.is_piped else level.fed)
            level.command.before = self.work.size
        return level.command

    def _finish(self, level: Level, is_piped: bool = False) -> None:
        """Termina la orden. `is_piped` si le pasa su resultado a la que sigue."""
        depth = len(self.levels)
        self._word(level)
        if len(self.levels) > depth:  # la palabra era un «if»
            return
        level = self.levels[-1]  # con un «done», la orden que termina es todo el grupo
        command, level.command, level.target = level.command, None, ""
        if command and level.kind == "=(":
            level.listed += command.words
        if command and not level.is_skipped:
            start, command.end = command.start, self.at
            command.text, command.start = self.text[start:self.at], self._place(start)
            if level.name and command.words and not command.is_group:  # a() echo b, de zsh
                command.name, level.name = level.name, ""
            self.look(command)
            program = command.words[0].text if command.words else ""
            self.folders.done(level.turn, program, command.name, is_piped, level.is_piped)
            level.takes |= command.takes
            level.evals |= command.evals
            if command.source and not is_piped:
                level.sources.append(command.source)
        level.is_piped, level.piped = is_piped, command.source if command else None

    def _line(self, level: Level, text: str, start: int) -> None:
        if self.goal == len(self.levels) - 1 or self.goal >= 0 and self._frame() == self.goal:
            self.goal, self.at = -2, start
            return
        self.at = start  # la orden termina antes
        if level.pieces is not None or level.command or not level.is_piped:  # después de un «|», sigue en la otra
            self._finish(level)
            self.folders.next(self.levels[-1].turn, text)
        self.at = self.bodies.pop(start, start + 1)

    def _pipe(self, level: Level, text: str, start: int) -> None:
        self.at = start
        self._finish(level, not level.is_skipped)
        self.at = start + len(text)

    def _end(self, level: Level, text: str, start: int) -> None:
        self.at = start
        self._finish(level)
        self.at = start + len(text)
        level = self.levels[-1]
        self.folders.next(level.turn, text)
        if text[0] == ";" and len(text) > 1:
            level.is_skipped = level.kind == "case"
            self.is_strange |= not level.is_skipped
            self.folders.case(level.turn, text)

    def _redirect(self, level: Level, text: str, start: int) -> None:
        pieces = "".join(level.pieces or ())
        if level.is_bare and pieces.isdigit() and text[0] != "&":  # 2> archivo
            level.pieces = None
            text = pieces + text
        self._word(level)
        command = self._command(self.levels[-1], start)
        command.is_redirected = True
        self.levels[-1].target = text

    def _redirected(self, level: Level, command: Command, word: Word, is_bare: bool) -> None:
        operator, level.target = level.target, ""
        number, operator = operator.rstrip("<>&|-"), operator.lstrip("0123456789")
        if operator == "<<<":
            command.given.append(word)
        elif operator.startswith("<<"):
            self._heredoc(command, word, operator == "<<-", is_bare)
        elif operator in ("<", "<>"):
            command.reads.append(word)
        elif operator == "<&":
            command.reads.append(word._replace(text="&" + word.text))
        elif number in ("", "1") and not (word.text.isdigit() or word.text == "-"):
            command.saves.append(word)

    # --- El texto de un «<<FIN» ---

    def _frame(self) -> int:
        """El nivel donde empezó lo que se está leyendo: todo, o lo que va en un $(…)"""
        at = len(self.levels) - 1
        while at and self.levels[at].kind not in IN_WORD:
            at -= 1
        return at

    def _line_end(self) -> int:
        """Dónde termina la línea que se está leyendo, que puede tener comillas de varias. -1 si antes termina el $(…)"""
        at = self._frame()
        frame = self.levels[at]
        if frame.line >= self.at:
            return frame.line
        found = PLAIN_LINE.match(self.text, self.at)
        if found:
            frame.line = found.end() - 1
        else:
            self.work(AGAIN * 1000)
            reading = Shell(self.text, _nothing, self.work, None, None, self.windows)
            reading.at, reading.inners, reading.goal = self.at, self.inners + 1, bool(at)
            reading._check()
            for level in self.levels[at or 1:]:
                copied = Level(level.kind, level.start, None, Turn(()))
                copied.is_skipped, copied.is_braced = level.is_skipped, level.is_braced
                reading.levels.append(copied)
            while reading.at < len(self.text) and len(reading.levels) > reading.goal >= 0:
                reading._step()
            self.work(AGAIN * (reading.at - self.at))
            frame.line = reading.at if reading.goal == -2 else -1
        frame.next, frame.broken = frame.line + 1, self.text.find("\n", self.at, max(0, frame.line)) + 1
        return frame.line

    def _heredoc(self, command: Command, word: Word, is_dash: bool, is_bare: bool) -> None:
        """El texto que sigue a la línea, hasta la que solo tiene esa palabra. Si ninguna la tiene, también son órdenes."""
        if self.goal >= 0 and self._frame() == self.goal:
            return
        line = self._line_end()
        if line < 0:
            return
        at = self._frame()
        frame, start = self.levels[at], self.levels[at].next
        if at and not self.is_strange:  # en ${A:-$(…)}, bash lee distinto lo que tiene un «}» o una comilla
            self.is_strange = any(quote in BRACES for level in self.levels[:at] for quote in level.quotes)
        has_return = self.text[line - 1:line] == "\r"
        end, after = self._body_end(word.text, start, is_dash, has_return)
        if frame.broken:  # bash puede terminar el texto adentro de esas comillas
            self.work(AGAIN * (line - frame.broken))
            self.is_strange |= self._body_end(word.text, frame.broken, is_dash, has_return)[0] < start
        if end < 0:
            self._lose(start)
            command.given.append(Word(self.text[start:], self._place(start)))
            return
        body = self.text[start:end]
        text = re.sub(r"^\t+", "", body, flags=re.M) if is_dash and "\t" in body else body
        inner, raw = (), text.replace("$", LITERAL)
        if is_bare:
            level = self._inside(start, end, command.fed, "<<", None if text == body else text)
            raw, inner = "".join(level.pieces or ()), tuple(level.inner)
        command.given.append(Word(raw.replace(LITERAL, "$"), self._place(start), inner, raw if LITERAL in raw else ""))
        frame.next = self.bodies[line] = after

    def _body_end(self, word: str, start: int, is_dash: bool, has_return: bool) -> Tuple[int, int]:
        """Dónde empieza la línea que termina el texto, y dónde sigue lo demás. Se busca a mano: la palabra la escribió otro."""
        text, size = self.text, len(self.text)
        while start <= size:
            found = text.find(word, start) if word else start
            if found < 0:
                break
            line = max(start, text.rfind("\n", start, found) + 1)
            while is_dash and not word and text[found:found + 1] == "\t":
                found += 1
            before, after = text[line:found], found + len(word)
            after += has_return and text[after:after + 1] == "\r"
            if (not before or is_dash and not before.strip("\t")) and (after == size or text[after] == "\n"):
                return line, min(after + 1, size)
            end = text.find("\n", found)
            if end < 0:
                break
            start = end + 1
        return -1, -1

    # --- Lo que va adentro de otra cosa ---

    def _check(self, more: int = 0) -> None:
        if len(self.levels) + more > MAX_DEPTH or self.inners + more > MAX_INNER or len(self.levels[-1].quotes) > MAX_DEPTH:
            raise TooMuchWork

    def _push(self, kind: str, start: int, fed: Optional[Source]) -> Level:
        self.levels.append(Level(kind, start, fed, Turn(self.folders.now)))
        self.inners += kind in IN_WORD
        self._check()
        return self.levels[-1]

    def _group(self, level: Level, kind: str, start: int) -> Level:
        command = self._command(level, start)
        command.is_group, command.name, level.name = True, level.name, ""
        return self._push(kind, start, command.fed)

    def _inner(self, level: Level, text: str, start: int) -> None:
        self._add(level, "", start)
        self._push(text, start, STDIN if text == ">(" else self._command(level, start).fed)

    def _tick(self, level: Level, text: str, start: int) -> None:
        """Lo que va entre dos «`» es otro texto: ahí «\\`» abre otro, y una comilla no esconde el que cierra."""
        if self.windows:  # en PowerShell es como «\\»
            self.at = min(start + 1 + (self.windows == "ps1"), len(self.text))
            self._add(level, self.text[start:self.at][-1:], start)
            return
        found = TICKED.match(self.text, start + 1)
        self.is_strange |= not found
        end = found.end() - 1 if found else len(self.text)
        raw = self.text[start + 1:end]
        is_quoted = bool(level.quotes) and level.quotes[-1] != "<<"
        plain = re.sub(r"\\([$`\\\"])" if is_quoted else r"\\([$`\\])", r"\1", raw)
        self.at = min(end + 1, len(self.text))
        self._add(level, f"`{raw}`", start)
        inner = self._inside(start + 1, end, self._command(level, start).fed, "", None if plain == raw else plain)
        self._captured(level, Inner("`", together(inner.sources, self.work), inner.takes))

    @staticmethod
    def _captured(level: Level, inner: Inner) -> None:
        """Lo que da un $(…). Si está escrito ahí, es parte de la palabra: $(echo cu)rl"""
        source = inner.source
        if source and source.kind == "written" and not source.more and inner.kind in ("$(", "`") and not (
                level.quotes and level.quotes[-1] in BRACES and re.search("[{}]", source.text)):
            level.pieces[-1] = source.text.rstrip("\n").replace("$", LITERAL)
        else:
            level.inner.append(inner)

    def _number(self, level: Level, text: str, start: int) -> None:
        """Una cuenta, que puede tener $(…) adentro, y donde «<<» no es un <<FIN. Si no cierra con «))», son órdenes."""
        is_word = text[0] == "$"
        is_header = bool(level.command) and level.command.header == "for" and not level.command.words and level.pieces is None
        end = self._number_end(start + len(text)) if is_word or is_header or self._is_first(level) else -1
        if end < 0:
            self.at = start + len(text) - 1
            self._inner(level, "$(", start) if is_word else self._open(level, "(", start)
            return
        self.at = end + 2
        self.is_strange |= "$'" in self.text[start:end]  # bash cambia sus letras antes de hacer la cuenta
        level = self.levels[-1]
        if is_word:
            self._add(level, self.text[start:self.at], start)
        self._command(level, start)
        self._inside(start + len(text), end, None, "<<")
        if not is_word:
            level.command.words.append(Word(NUMBER, self._place(start)))
            if is_header:
                self._finish(level)

    def _number_end(self, start: int) -> int:
        """Dónde cierra una cuenta, o -1 si no lo es. En zsh una comilla no esconde un paréntesis: si por eso bash y zsh no
        coinciden, se lee como órdenes."""
        ends = [self._closing(start, pattern) for pattern in (IN_NUMBER, IN_NUMBER_OF_ZSH)]
        self.is_strange |= ends[0] != ends[1]
        return ends[0] if ends[0] == ends[1] else -1

    def _closing(self, start: int, pattern: Pattern) -> int:
        depth = 1
        for found in pattern.finditer(self.text, start):
            depth += {"(": 1, ")": -1}.get(found[0], 0)
            if not depth:
                self.work(AGAIN * (found.end() - start))
                return found.start() if self.text[found.end():found.end() + 1] == ")" else -1
        self._lose(start)
        return -1

    def _lose(self, start: int) -> None:
        """Lo que empieza ahí no termina, y se buscó hasta el final."""
        self.is_strange = True
        self.work((len(self.text) - start) // 2)

    def _is_first(self, level: Level) -> bool:
        """Si lo que sigue va donde va una orden."""
        command = level.command
        return level.pieces is None and not level.target and not level.is_skipped and (command is None or not (
            command.words or command.is_group or command.header or command.is_redirected))

    def _empty(self, level: Level, text: str, start: int) -> None:
        """nombre()"""
        if level.is_skipped:
            self._add(level, text, start)
            return
        if level.target:
            self._word(level)
        words = level.command.words if level.command else []
        name = words[0].text if len(words) == 1 and level.pieces is None else "" if words else "".join(level.pieces or ())
        if name and not name.endswith("="):
            level.pieces, level.inner, level.command, level.name = None, [], None, name
        elif not self._is_first(level):  # y sin nombre, en zsh, se corre ahí mismo
            self._add(level, text, start)

    def _open(self, level: Level, text: str, start: int) -> None:
        if level.is_skipped and level.kind == "case":  # case a in (b) …, y también @(b|c)) …
            if level.pieces is None and not level.is_opened and not (level.command and level.command.words):
                level.is_opened = True
            else:
                level.parens += 1
                self._add(level, text, start)
        elif self._is_first(level):
            self._group(level, "((", start)
        elif level.pieces and level.pieces[-1][-1:] == "=" and level.pieces != ["="] or self._is_list(level):
            self._push("=(", start, None).is_skipped = True
        else:
            self._add(level, "", start)
            self._push(text, start, self._command(level, start).fed)

    @staticmethod
    def _is_list(level: Level) -> bool:
        """for a (b c) …, de zsh"""
        return bool(level.command) and level.command.header == "for" and len(level.command.words) == 1 and level.pieces is None

    def _close(self, level: Level, text: str, start: int) -> None:
        if level.kind == "case" and level.is_skipped:
            if level.parens:
                level.parens -= 1
                self._add(level, text, start)
                return
            level.pieces = level.command = None
            level.is_skipped = level.is_piped = level.is_opened = False
            self.folders.case(level.turn, "")
            return
        size = len(self.levels) - 1
        while size and self.levels[size].kind in ("{", *OPENS):
            size -= 1
        if self.levels[size].kind in IN_WORD | {"(("}:
            self.at = start
            self._word(self.levels[-1])  # el último «fi» cierra lo suyo
            self.is_strange |= len(self.levels) > size + 1
            while len(self.levels) > size + 1:
                self._pop(start)
            self._pop(start + 1)
        else:
            self.is_strange = True
            self._end(level, text, start)

    def _curly(self, level: Level, text: str, start: int) -> None:
        is_alone = level.pieces is None and not level.target and self.text[start + 1:start + 2] in ("", *" \t\r\n;&|)<>")
        command = level.command
        if text == "{" and is_alone and self._is_first(level):
            self._group(level, text, start)
        elif text == "{" and is_alone and command and command.header == "case" and len(command.words) == 1:  # el de zsh
            self._finish(level)
            level.is_skipped = level.is_braced = True
        elif text == "}" and is_alone and (level.kind == "{" or level.is_braced):  # en zsh no hace falta un «;» antes
            self.at = start
            self._finish(level)
            self._pop(start + 1)
        else:
            self.is_strange |= text == "}" and self._is_first(level)
            self._add(level, text, start, True)

    def _pop(self, end: int) -> None:
        """Termina el nivel, y le da al de afuera lo que tenía. `end` es dónde termina lo que lo cierra."""
        level, depth = self.levels[-1], len(self.levels)
        self._finish(level)
        if len(self.levels) < depth:  # ya lo cerró su última palabra
            return
        while len(self.levels) > depth:
            self._pop(end)
        self.at = end
        self.levels.pop()
        self.folders.leave(level.turn, level.kind, level.kind == "((" or level.kind in IN_WORD)
        outer = self.levels[-1]
        self.inners -= level.kind in IN_WORD
        if level.kind in IN_WORD:
            self._pop_inner(level, outer, self.text[level.start:end])
            return
        command = self._command(outer, level.start)
        command.source, command.takes, command.evals = together(level.sources, self.work), level.takes, level.evals

    def _pop_inner(self, level: Level, outer: Level, raw: str) -> None:
        if level.kind == "=(" and self._is_list(outer):
            outer.command.words += [Word("in", self._place(level.start)), *level.listed]
            self._finish(outer)
        elif level.kind == "=(":
            self._add(outer, " ".join(word.raw or word.text for word in level.listed), level.start)
            outer.inner += [inner for word in level.listed for inner in word.inner]
        else:
            self._add(outer, raw, level.start)
            self._captured(outer, Inner(level.kind, together(level.sources, self.work), level.takes))
