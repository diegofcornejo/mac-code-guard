"""El código de JavaScript o de Python, separado en nombres, textos y marcas.

Para saber qué recibe un nombre hay que saber dónde empieza y termina cada cosa. Una comilla dentro de una expresión regular, o
un texto con otro adentro, hacen que lo que sigue parezca un texto y no se mire. Por eso, si algo se puede leer de dos formas, o
no cierra, se dice: en ese archivo no se sabe qué es un nombre y qué no.
"""
import re
from array import array
from typing import Dict, List, Tuple

NAME, TEXT, PIECE, NUMBER, PATTERN, MARK, LINE = range(7)  # PIECE es lo escrito en un texto que además tiene «${…}»
MAX_CODE = 3_000_000  # letras. Lo que es más largo no se separa

# En los patrones, lo que se repite va de a muchas letras: de a una, cada letra pide su lugar en la memoria
OPENS = {"(": ")", "[": "]", "{": "}"}
COMMON = r"(?P<open>[(\[{])|(?P<close>[)\]}])"
IN_JS = re.compile(
    r"(?P<space>\s+|//[^\n\r\u2028\u2029]*|/\*.*?\*/)|(?P<name>\#?(?:[^\W\d]|\$)[\w$]*)"
    r"|(?P<number>\d\w*(?:\.\d\w*)?|\.\d\w*)|(?P<text>\"[^\"\\\n]*(?:\\.[^\"\\\n]*)*\"|'[^'\\\n]*(?:\\.[^'\\\n]*)*')"
    rf"|(?P<quote>`)|{COMMON}|(?P<slash>/)"
    r"|(?P<mark>=>|\.\.\.|\?\.(?!\d)|[=!]==?|\*\*=?|\+\+|--|&&=?|\|\|=?|\?\?=?|<<=?|>>>?=?|[-+*%&|^<>]=?|[=!~?:;,.@])", re.S)
IN_PY = re.compile(
    r"(?P<space>(?:[^\S\n\r]+|\\\r?\n|\#[^\n\r]*)+)|(?P<line>\r\n?|\n)"
    r"|(?P<text>(?:[uU]|[bB]?[rR]?|[rR][bB])(?:\"\"\"[^\\\"]*(?:(?:\\.|\"(?!\"\"))[^\\\"]*)*\"\"\""
    r"|'''[^\\']*(?:(?:\\.|'(?!''))[^\\']*)*'''"
    r"|\"(?!\"\")[^\"\\\n]*(?:\\.[^\"\\\n]*)*\"|'(?!'')[^'\\\n]*(?:\\.[^'\\\n]*)*'))"
    r"|(?P<quote>(?:[fFtT][rR]?|[rR][fFtT])(?:\"\"\"|'''|[\"']))|(?P<name>[^\W\d]\w*)"
    rf"|(?P<number>\d\w*(?:\.\d\w*)?|\.\d\w*)|{COMMON}"
    r"|(?P<mark>\*\*=?|//=?|>>=?|<<=?|->|:=|\.\.\.|[-+*/%&|^@<>=!]=?|[~:;,.])", re.S)
IN_TEMPLATE = re.compile(r"(?:[^`\\$]+|\\.|\$(?!\{))+", re.S)
IN_SPEC = re.compile(r"[^{}\n]+")  # f"{a:>10}"
LITERAL = re.compile(
    r"/(?!/)[^\\/\[\n]*(?:(?:\\[^\n]|\[[^\]\\\n]*(?:\\[^\n][^\]\\\n]*)*\])[^\\/\[\n]*)*/[a-z]*")  # /a[/]b/g
AS_COMMENT = re.compile(r"<!--|(?<![^\n])[^\S\n]*-->")  # también empiezan un comentario, según cómo se lea el archivo
SHOWN_AS = re.compile(r"\s*=?\s*(?:![rsa])?(?=[:}])")  # f"{a!r}" y f"{a=}"
# Después de estas palabras empieza un valor, y «/» no es dividir
ASKS = frozenset("return typeof case in instanceof delete void do else throw new default extends".split())
UNSURE = frozenset("of await yield async let get set static".split())  # y estas también pueden ser un nombre
CONDITIONS = frozenset("if while for with".split())  # lo que va entre paréntesis después no es un valor


def _in_text(quote: str) -> "re.Pattern[str]":
    """Lo escrito en f"…{", hasta lo que no lo es. En uno que no es «r», «\\N{…}» es una letra."""
    mark, is_raw = quote.lstrip("rRfFtT"), "r" in quote.lower()
    named = "" if is_raw else r"\\N\{[^{}\n]*\}|"
    line = "" if len(mark) == 3 else r"\n"
    inside = f"(?!{mark}){mark[0]}|" if len(mark) == 3 else ""
    return re.compile(rf"(?:{named}{inside}[^\\{{}}{mark[0]}{line}]+|\\(?:[^{{}}]|(?=[{{}}]))|\{{\{{|\}}\}})+", re.S)


IN_TEXT: Dict[str, "re.Pattern[str]"] = {}


class Pieces:
    """Cada cosa del código, en orden: qué dice, qué es, y dónde está."""

    def __init__(self, code: str, language: str) -> None:
        """`language` es "js", "ts" o "py". En "js" puede haber etiquetas de HTML escritas entre el código, y en "ts" no."""
        self.code, self.is_js, self.has_tags = code, language != "py", language == "js"
        self.words: List[str] = []
        self.kinds = bytearray()
        self.starts, self.ends = array("L"), array("L")
        self.mates = array("l")  # de lo que abre, dónde cierra, y al revés. De lo demás, -1
        self.inside = array("l")  # qué lo tiene adentro, o -1
        self.breaks = bytearray()  # si empieza otra línea justo antes
        self.is_odd = len(code) > MAX_CODE  # si no se pudo separar bien
        self.seen: Dict[str, str] = {}
        self.open: List[Tuple[int, str]] = []  # lo que está abierto, y con qué cierra
        self.is_new_line = False
        if not self.is_odd:
            self._split()
            self.is_odd = self.is_odd or bool(self.open)
        self._add(LINE, "", len(code), len(code))  # siempre hay algo después de lo último, y antes de lo primero

    def _add(self, kind: int, word: str, start: int, end: int) -> int:
        self.words.append(self.seen.setdefault(word, word))
        self.kinds.append(kind)
        self.starts.append(start)
        self.ends.append(end)
        self.mates.append(-1)
        self.inside.append(self.open[-1][0] if self.open else -1)
        self.breaks.append(self.is_new_line)
        self.is_new_line = False
        return len(self.words) - 1

    def _opens(self, word: str, closes: str, start: int, end: int) -> None:
        self.open.append((self._add(MARK, word, start, end), closes))

    def _closes(self, word: str, start: int, end: int) -> None:
        if not self.open or self.open[-1][1] != word:
            self.is_odd = True
            self._add(MARK, word, start, end)
            return
        opened, _ = self.open.pop()
        self.mates[opened] = self._add(MARK, word, start, end)
        self.mates[-1] = opened

    def _split(self) -> None:
        code, at, is_js = self.code, 0, self.is_js
        match = (IN_JS if is_js else IN_PY).match
        if code.startswith("#!"):
            at = code.find("\n") if "\n" in code else len(code)
        while at < len(code):
            closes = self.open[-1][1] if self.open else ""
            if closes and closes not in ")]}":
                at = self._in_quote(at, closes)
                continue
            found = match(code, at)
            if not found:
                self.is_odd = True
                self._add(MARK, code[at], at, at + 1)
                at += 1
                continue
            kind, start, at = found.lastgroup, at, found.end()
            word = found[0]
            if kind == "space":
                self.is_new_line = self.is_new_line or is_js and any(one in word for one in "\n\r\u2028\u2029")
            elif kind == "name":
                self._add(NAME, word, start, at)
            elif kind == "text":
                self._add(TEXT, word, start, at)
            elif kind == "number":
                self._add(NUMBER, word, start, at)
            elif kind == "open":
                self._opens(word, OPENS[word], start, at)
            elif kind == "close":
                self._closes(word, start, at)
            elif kind == "quote":
                self._opens(word, word.lstrip("rRfFtT"), start, at)
            elif kind == "line":
                if not self.open and self.kinds and self.kinds[-1] != LINE:
                    self._add(LINE, word, start, at)
            elif kind == "slash":
                at = self._slash(start)
            else:
                at = self._mark(word, start, at)

    def _mark(self, word: str, start: int, end: int) -> int:
        opened = self.words[self.open[-1][0]] if self.open else ""
        if self.is_js:
            # <a>…</a> es otro lenguaje dentro de este: ahí una comilla es una letra más
            if word == "<" and self.has_tags and not self._is_after_value() or word in ("<", "--") and AS_COMMENT.match(
                    self.code, start if word == "<" else max(0, self.code.rfind("\n", 0, start) + 1)):
                self.is_odd = True
        elif opened == "f{":
            shown = SHOWN_AS.match(self.code, start)
            if shown and shown.end() > start:
                return shown.end()
            if word == ":":  # lo que sigue dice cómo se muestra
                spec = IN_SPEC.match(self.code, end)
                self._add(PIECE, "", start, spec.end() if spec else end)
                return spec.end() if spec else end
        self._add(MARK, word, start, end)
        return end

    def _in_quote(self, at: int, closes: str) -> int:
        """Lo que hay dentro de un texto que puede tener algo que no lo es."""
        code, opened = self.code, self.words[self.open[-1][0]]
        if closes != "`" and opened not in IN_TEXT:
            IN_TEXT[opened] = _in_text(opened)
        found = (IN_TEMPLATE if closes == "`" else IN_TEXT[opened]).match(code, at)
        if found:
            self._add(PIECE, found[0], at, found.end())
            at = found.end()
        if code.startswith(closes, at):
            self._closes(closes, at, at + len(closes))
            return at + len(closes)
        if closes == "`" and code.startswith("${", at):
            self._opens("${", "}", at, at + 2)
            return at + 2
        if closes != "`" and code.startswith("{", at):
            self._opens("f{", "}", at, at + 1)
            return at + 1
        self.is_odd = True  # no cerró en su línea, o en ninguna
        self.open.pop()
        return at + (at == self.starts[-1])

    def _is_after_value(self) -> bool:
        """Si lo de antes es un valor: después de eso, «/» es dividir y «<» es comparar."""
        last = len(self.words) - 1
        if last < 0:
            return False
        word, kind = self.words[last], self.kinds[last]
        if kind == NAME:
            return word not in ASKS or self.words[last - 1] in (".", "?.")
        return kind != MARK or word in (")", "]", "}", "`", "++", "--")

    def _slash(self, start: int) -> int:
        last = len(self.words) - 1
        word = self.words[last] if last >= 0 else ""
        found = LITERAL.match(self.code, start)
        is_value = self._is_after_value()
        if word == ")" and self.kinds[last] == MARK:  # if (a) /b/.test(c)
            opened = self.mates[last]
            is_value = not (found and opened > 0 and self.words[opened - 1] in CONDITIONS)
        elif found and (word in UNSURE or word in ("}", "++", "--")) and re.search(r"[\"'`(){}\[\]]", found[0]):
            self.is_odd = True  # puede ser cualquiera de las dos cosas, y no da lo mismo
        if found and not is_value:
            self._add(PATTERN, found[0], start, found.end())
            return found.end()
        self.is_odd = self.is_odd or not is_value
        end = start + 1 + self.code.startswith("=", start + 1)
        self._add(MARK, self.code[start:end], start, end)
        return end
