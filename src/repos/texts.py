"""Qué texto le da un programa a la Terminal, en JavaScript, Python, PHP o Ruby: exec(cmd), spawn("sh", ["-c", cmd]).

Se unen los pedazos que están escritos ahí, y se busca lo que se le dio a cada nombre. No se corre nada: de lo que no se sabe
queda el nombre, como una variable de la Terminal.
"""
import os
import re
import sys
from bisect import bisect
from shlex import quote
from typing import Dict, Iterable, Iterator, List, NamedTuple, Optional, Set, Tuple

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE]

from domains import TooMuchWork  # noqa: E402

# Al llegar a cualquiera de estos, el archivo no se terminó de mirar, y se dice
MAX_LETTERS = 1_000_000  # de lo que se le da a una sola orden
MAX_READ = 5_000_000  # y a todas las de un archivo
MAX_GIVEN = 200_000  # veces que los nombres que importan reciben algo
MAX_ROUNDS = 10  # nombres que salen de otros nombres
MAX_WORDS = 1000

RUNNERS = r"(?:exec|execSync|execFile|execFileSync|spawn|spawnSync|system|popen|Popen|check_output|check_call)"
MODULE = r"(?:node:)?(?:child_process|subprocess|os|pty|execa|cross-spawn|shelljs|zx)"
OWNER = r"(?:[\w$]{1,60}\.|require\([^()]{0,60}\)\.){0,2}"
RENAMED = re.compile(  # exec con otro nombre: {exec: go}, exec as go, go = cp.exec, run = promisify(exec)
    rf"\b{RUNNERS}\s{{1,9}}as\s{{1,9}}([\w$]{{1,60}})|[{{,]\s{{0,99}}{RUNNERS}\s{{0,9}}:\s{{0,9}}([\w$]{{1,60}})\s{{0,99}}[,}}]"
    rf"|(?<![\w$.])([\w$]{{1,60}})\s{{0,9}}=\s{{0,9}}(?:{OWNER}promisify\s{{0,9}}\(\s{{0,9}})?{OWNER}{RUNNERS}"
    r"(?=\s{0,9}(?:[;,)\n]|\Z))")
MODULES = re.compile(  # y el módulo que lo tiene
    rf"(?<![\w$.])([\w$]{{1,60}})\s{{0,9}}=\s{{0,9}}(?:await\s{{1,9}}import|require)\s{{0,9}}\(\s{{0,9}}[\"'`]{MODULE}[\"'`]"
    rf"|\bimport\s{{1,9}}(?:\*\s{{0,9}}as\s{{1,9}})?([\w$]{{1,60}})\s{{1,9}}from\s{{1,9}}[\"']{MODULE}[\"']"
    rf"|\bimport\s{{1,9}}(?:[\w.]{{1,60}}\s{{0,9}},\s{{0,9}}){{0,9}}(?:subprocess|os|pty)\s{{1,9}}as\s{{1,9}}(\w{{1,60}})")

STRING = re.compile(r"\"[^\"\\\n]*(?:\\.[^\"\\\n]*){0,500}\"|'[^'\\\n]*(?:\\.[^'\\\n]*){0,500}'", re.S)
QUOTED = re.compile(r"(?:(?<![\w$])[rbfuRBFU]{1,2})?(?:\"\"\"|'''|[\"'`])")
TOKEN = re.compile(
    rf"(?P<literal>{QUOTED.pattern})" r"|(?P<name>(?:[^\W\d]|\$)[\w$]*(?:(?:\??\.|->|::)(?:[^\W\d]|\$)[\w$]*)*)"
    r"|(?P<plus>\+|\.(?=\s{0,9}[\"'$]))|(?P<open>[\[({])|(?P<close>[\])}])|(?P<end>[;\n])|(?P<comma>,)|(?P<space>[^\S\n]+)"
    r"|(?P<other>.)", re.S)
ENDS = {mark: re.compile(rf"\\.|{mark}" + ("" if len(mark) == 3 or mark == "`" else r"|\n"), re.S)
        for mark in ('"""', "'''", '"', "'", "`")}
ESCAPE = re.compile(r"\\(?:x([0-9a-fA-F]{2})|u([0-9a-fA-F]{4})|u\{([0-9a-fA-F]{1,5})\}|(\n)|(.))", re.S)
LETTERS = {"n": "\n", "t": "\t", "r": "\r", "0": ""}
GOES_ON = re.compile(r"\s{0,999}(?:[+)\]}]|\.\s{0,9}[\"'$(\w])")  # la línea siguiente es del mismo valor
JOIN = re.compile(r"\s{0,99}\.\s{0,9}join\s{0,9}\(")
SEPARATOR = re.compile(r"\s{0,9}([\"'`])([^\"'`]{0,20})\1\s{0,9}\)")
NOT_A_VALUE = frozenset("new await async const let var return function str String Path true false True False None null "
                        "undefined not and or if else lambda in is".split())
ASSIGNS = re.compile(
    r"(?<![\w$])((?:[^\W\d]|\$)[\w$]{0,99})(?:[ \t]{0,9}:[ \t]{0,9}[\w<>\[\]|.]{1,60})?\s{0,9}(\+|\|\|)?=(?![=>~])"
    r"|(?<![\w$])[\"']?((?:[^\W\d]|\$)[\w$]{0,99})[\"']?\s{0,9}(?::|=>)(?=\s{0,99}[\"'`\[rbf])")
SPACES = re.compile(r"\s*")
LAST = re.compile(r"[\w$]*\Z")


def unescaped(text: str) -> str:
    """Un texto, con las letras que están escritas con una barra."""
    return ESCAPE.sub(_letter, text)


def _letter(found: "re.Match[str]") -> str:
    code = found[1] or found[2] or found[3]
    if code:
        return chr(min(int(code, 16), 0x10FFFF))
    return "" if found[4] else LETTERS.get(found[5], found[5])


def literal_at(code: str, found: "re.Match[str]", limit: int) -> Tuple[str, int]:
    """Lo que hay entre comillas, y dónde termina."""
    mark = found[0].lstrip("rbfuRBFU")
    start = found.end()
    for end in ENDS[mark].finditer(code, start, limit):
        if end[0][0] != "\\":
            return unescaped(code[start:end.start()]), end.end() if end[0] != "\n" else end.start()
    return unescaped(code[start:limit]), limit


class Given(NamedTuple):
    """Un lugar donde un nombre recibe algo."""
    place: int
    start: int  # del valor
    is_more: bool  # con «+=»


class Texts:
    def __init__(self, code: str) -> None:
        self.code = code
        self.given: Dict[str, List[Given]] = {}  # por la última parte: «a.cmd», «cmd:» y «cmd» son lo mismo
        self.read = self.count = 0
        self.passed = 0  # hasta dónde llegó `regions`
        self.open: Set[int] = set()  # los valores que se están leyendo: a = b, b = a
        self.choices: List[int] = []

    def prepare(self, starts: Iterable[int]) -> None:
        """Busca todo lo que reciben los nombres de esos lugares, y los que salgan de ahí."""
        places = dict.fromkeys(starts)
        seen = set(places)
        for _ in range(MAX_ROUNDS + 1):
            used = {one: None for start in places for one in self._names_in(start)}
            self._find({name for name, _ in used} - self.given.keys())
            values = [one.start for name, place in used for one in self._given_to(name, place)]
            places = {start: None for start in values if start not in seen}
            seen.update(places)
            if not places:
                break

    def _names_in(self, start: int) -> Iterator[Tuple[str, int]]:
        """Los nombres que mira `words` ahí, y dónde. Termina en el mismo lugar que él, y tampoco mira los que van entre llaves:
        son de una función, o de lo que otra recibe."""
        at, limit, depth, braces, last = start, min(len(self.code), start + MAX_LETTERS), 0, 0, "plus"
        while at < limit:
            found = TOKEN.match(self.code, at, limit)
            assert found
            kind, at = str(found.lastgroup), found.end()
            if kind == "end" and not depth and (found[0] == ";" or last != "plus" and not GOES_ON.match(self.code, at)):
                break
            if kind == "literal":
                at = literal_at(self.code, found, limit)[1]
            elif kind == "name" and not braces and found[0] not in NOT_A_VALUE and self.code[at:at + 1] != "(":
                yield self._last(found[0]), found.start()
            depth += (kind == "open") - (kind == "close")
            braces += (found[0] == "{") - (found[0] == "}")
            if depth < 0:
                break
            last = last if kind in ("space", "end") else kind
        self._work(at - start)

    def _find(self, wanted: Set[str]) -> None:
        """Todo lo que recibe cada uno de esos nombres."""
        self.given.update((name, []) for name in wanted)
        for found in ASSIGNS.finditer(self.code) if wanted else ():
            name = found[1] or found[3]
            if name in wanted:
                self.count += 1
                if self.count > MAX_GIVEN:
                    raise TooMuchWork
                self.given[name].append(Given(found.start(), found.end(), found[2] == "+"))

    def _given_to(self, name: str, place: int) -> List[Given]:
        """Lo que tiene un nombre en ese lugar: lo último que recibió antes, y si no, lo primero."""
        given = self.given.get(name, [])
        last = max(1, bisect(given, (place,)))
        first = next((number for number in range(last - 1, -1, -1) if number < len(given) and not given[number].is_more), 0)
        self._work(last - first)
        return given[first:last]

    def _work(self, size: int) -> None:
        self.read += size
        if self.read > MAX_READ:
            raise TooMuchWork

    @staticmethod
    def _last(name: str) -> str:
        found = LAST.search(name)
        return found[0] if found else ""

    def words(self, start: int, depth: int = 0) -> List[str]:
        """Los textos que recibe una llamada, desde su paréntesis, o un nombre, desde su «=»."""
        words: List[str] = []
        self.choices = [0]  # cuáles pueden ser lo primero: a ? "b" : "c"
        choices, is_choice = self.choices, False
        joins: List[Tuple[str, int, Optional[str]]] = []  # cada paréntesis abierto, dónde empieza y con qué se une
        braces = 0  # cuántos de esos son una llave
        is_joined = was_literal = False
        limit = min(len(self.code), start + MAX_LETTERS)
        at = start

        more: List[str] = []  # lo que se le suma al último. Se une una sola vez: cada suma lo copiaría entero

        def join_more() -> None:
            if more:
                words[-1] += "".join(more)
                more.clear()

        def add(text: str) -> None:
            nonlocal is_joined, is_choice
            if is_joined and words:
                more.append(text)
            else:
                join_more()
                choices.extend([len(words)] if is_choice else [])
                words.append(text)
            is_joined = is_choice = False

        while at < limit and len(words) < MAX_WORDS:
            found = TOKEN.match(self.code, at, limit)
            assert found
            kind, at = found.lastgroup, found.end()
            if kind == "space":
                continue
            if kind == "literal":
                text, at = literal_at(self.code, found, limit)
                join = JOIN.match(self.code, at)
                if join:  # " ".join([…]), de Python
                    joins.append(("(", len(words), text))
                    at = join.end()
                else:
                    is_joined = is_joined or was_literal
                    add(text)
                was_literal = True
                continue
            if kind == "end" and not joins:
                if found[0] == ";" or not is_joined and words and not GOES_ON.match(self.code, at):
                    break
                continue
            if kind == "end":
                continue
            was_literal = False
            if kind == "plus":
                is_joined = bool(words)
            elif kind == "name":
                if self.code[at:at + 1] == "(" or found[0] in NOT_A_VALUE or braces:
                    is_joined = is_joined and self.code[at:at + 1] == "("
                    continue
                values = self._value(found[0], found.start(), depth)
                if is_joined or not values:
                    add(" ".join(values) or "${" + self._last(found[0]) + "}")
                else:
                    join_more()
                    words += values
            elif kind == "open":
                joins.append((found[0], len(words), None))
                braces += found[0] == "{"
            elif kind == "close":
                if not joins:
                    break
                mark, first, separator = joins.pop()
                braces -= mark == "{"
                join = JOIN.match(self.code, at) if mark == "[" else None
                end = SEPARATOR.match(self.code, join.end()) if join else None
                if end:
                    at, separator = end.end(), ESCAPE.sub(_letter, end[2])
                if separator is not None:
                    join_more()
                    words[first:] = [separator.join(words[first:])]
            else:
                is_joined, is_choice = False, found[0] in "?:|&" and not joins
        else:
            if limit < len(self.code) or len(words) == MAX_WORDS:
                raise TooMuchWork
        join_more()
        self.choices = choices
        self._work(at - start)
        return words

    def _value(self, name: str, place: int, depth: int) -> List[str]:
        """Los textos que tiene un nombre en ese lugar."""
        words: List[str] = []
        for one in self._given_to(self._last(name), place):
            if one.place == place or one.start in self.open:
                continue
            if depth == MAX_ROUNDS:
                raise TooMuchWork
            self.open.add(one.start)
            more = self.words(one.start, depth + 1)
            self.open.remove(one.start)
            if one.is_more and words and more:
                words[-1] += more[0]
            else:
                words += more
        return words

    def regions(self, start: int) -> Iterator[Tuple[int, int]]:
        """Dónde están los textos que recibe una llamada, o un nombre que se usa ahí."""
        depth, at = 0, start
        limit = min(len(self.code), start + MAX_LETTERS) if start >= self.passed else 0  # ya se vio con la de afuera
        while depth >= 0 and at < limit:
            found = TOKEN.match(self.code, at)
            assert found
            at = self.passed = found.end()
            depth += bool(found["open"]) - bool(found["close"])
            if found["literal"]:
                at = literal_at(self.code, found, min(len(self.code), found.end() + MAX_LETTERS))[1]
                yield found.start(), at
            elif found["name"]:
                for one in self.given.pop(self._last(found[0]), ()):  # cada nombre, una vez
                    quoted = QUOTED.match(self.code, SPACES.match(self.code, one.start).end())
                    if quoted:
                        yield one.start, literal_at(self.code, quoted, min(len(self.code), one.start + MAX_LETTERS))[1]

    def commands(self, start: int) -> Iterator[str]:
        """Las órdenes que puede recibir la Terminal en ese lugar."""
        words = self.words(start)
        for number in self.choices if words else ():
            yield from words[number:number + 1]
        if len(words) > 1:
            yield " ".join(map(quote, words))  # spawn("sh", ["-c", …])


def tagged(code: str, start: int) -> str:
    """Lo que hay entre los acentos de $`…`."""
    found = TOKEN.match(code, start)
    text, end = literal_at(code, found, min(len(code), start + MAX_LETTERS)) if found and found["literal"] else ("", start)
    if end == start + MAX_LETTERS:
        raise TooMuchWork
    return text


def names_of(pattern: "re.Pattern[str]", code: str) -> Set[str]:
    """Los nombres que da ese patrón."""
    return {found[found.lastindex or 0] for found in pattern.finditer(code)}
