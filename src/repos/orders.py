"""Cómo se escriben las rutas de un programa y las órdenes que corre: para saber si corre un archivo que se descargó, o si una
orden corre lo que descarga otra.

Un nombre puede tener muchos textos, y se prueban todos. Lo que no se ve queda como su código entre dos marcas, y así lo mismo
es siempre lo mismo. Cuando son demasiados no se deja ninguno por fuera: queda dicho que puede ser cualquiera.
"""
import os
import re
import sys
from bisect import bisect_left
from itertools import islice, product
from posixpath import normpath
from shlex import quote
from typing import Any, Container, Dict, Iterator, List, Sequence, Set, Tuple, Union
from zlib import crc32

sys.path[:0] = [os.path.dirname(os.path.realpath(__file__))]

from given import GIVES_EACH, Part  # noqa: E402
from pieces import MARK, NAME, TEXT  # noqa: E402
from texts import unescaped  # noqa: E402
from values import MAX_DEPTH, STEP, UNKNOWN, Value, Values  # noqa: E402

THE_FILE = "${THE_FILE}"  # cómo se lee en una orden un archivo que se busca
ANY_FILE = "${ANY_FILE}"  # si se guardó algo con demasiados nombres: puede ser cualquiera
MAX_SPELLED = 300  # maneras de escribir un texto
MAX_WAYS = 40  # de esas, las que se prueban de cada cosa que hay en una orden, si no se busca un archivo
MAX_VALUES = 2000  # que puede tener la orden
MAX_ITEMS = 200  # de una lista, donde se busca qué corre
WORD_COST = 500  # lo que cuesta volver a armar una palabra de una orden
COPIED = 50  # letras que se copian en lo que cuesta mirar una cosa
SHORT = 1000  # letras, antes y después, donde un nombre de una o dos letras es el mismo
SYMBOL = re.compile("\ue002[^\ue003]*\ue003")
WORDS = re.compile(r"[^\s;&|<>()]+|[;&|(\n]")


class Orders(Values):
    def __init__(self, *args: Any) -> None:
        super().__init__(*args)
        self.folders: Set[str] = set()  # donde puede correr la última orden
        self.is_cut = False  # si alguna se podía escribir de demasiadas maneras
        self.spelled: Dict[Tuple[Union[int, str], int, int], Set[str]] = {}
        self.answers: Dict[str, List[Part]] = {}  # lo que devuelven las funciones de cada nombre
        self.each: Dict[str, List[Part]] = {}  # las cosas de las listas que recorre cada nombre
        self.lists: Dict[str, List[Part]] = {}  # y las de las que recibe

    # --- Por dónde se nombra un archivo que se guardó ---

    def told_to(self, name: str) -> List[Part]:
        """Lo que recibe con cada llamada un nombre de una función, y dónde está: de «to», en save(u, "a"), es «"a"»."""
        if not re.fullmatch(r"[^\W\d][\w$]*", name):
            return []
        pieces = self.names.pieces
        return [(pieces.starts[one.start], pieces.ends[one.end - 1]) for one in self.names.uses(name).given
                if one.how == "told" and one.end > one.start]

    def paths(self, start: int, end: int) -> Set[str]:
        """Cómo se puede escribir la ruta que hay en ese lugar: con cada nombre, y con lo que recibe."""
        pieces = self.names.pieces
        first, last = bisect_left(pieces.starts, start), bisect_left(pieces.starts, end)
        found = {normpath(one) for one in self._spelled(first, last, start) if one} if first < last else set()
        return found | {
            normpath(f"{folder}/{one}") for folder in self._entered(start) for one in found if one[0] not in "/\ue002$"}

    def texts_of(self, part: Part) -> Set[str]:
        """Cómo se puede escribir un valor, como lo lee una Terminal."""
        return set(map(as_variable, self._spelled(*part, self.names.pieces.starts[part[0]])))

    def asked(self, place: int) -> Part:
        """Dónde está lo que recibe el pedido que hay en ese lugar: en Path(a).rename(b), «Path(a)»."""
        pieces, at = self.names.pieces, bisect_left(self.names.pieces.starts, place)
        start = self.names.start_of(at)
        return (pieces.starts[start], pieces.ends[at - 1]) if 0 <= start < at else (0, 0)

    def _moves(self, places: List[int]) -> List[Tuple[int, Set[str], Set[str]]]:
        """Lo que cambian de lugar esas funciones: dónde está cada una, de dónde y a dónde."""
        moves = []
        for place in places:
            parts = self._received(place) or []
            at = bisect_left(self.names.pieces.ends, place)
            before = self.names.start_of(at - 2) if len(parts) == 1 else -1  # Path(a).rename(b)
            pairs = [(before, at - 2), parts[0]] if 0 <= before < at - 2 else parts[:2]
            if len(pairs) == 2:
                origins, targets = ({normpath(one) for one in self._spelled(*part, place) if one} for part in pairs)
                moves.append((place, origins, targets))
        return moves

    def moves_as_orders(self, places: List[int]) -> Iterator[Tuple[int, str]]:
        for place, origins, targets in self._moves(places):
            self.is_cut = self.is_cut or len(origins) * len(targets) > MAX_WAYS * 5
            for origin, target in islice(product(sorted(origins), sorted(targets)), MAX_WAYS * 5):
                yield place, f'cp "{as_variable(origin)}" "{as_variable(target)}"'

    def moved(self, files: Set[str], places: List[int]) -> Set[str]:
        """Esos archivos, y dónde los dejan las funciones que los cambian de lugar."""
        moves = [(origins, targets) for _, origins, targets in self._moves(places)]
        for _ in range(len(moves)):
            found = {one for origin, target in moves for file in origin & files for path in target
                     for one in (path, f"{path}/{file.rpartition('/')[2]}")} - files
            if not found:
                break
            files = files | found
        return files

    # --- Las órdenes ---

    def scripts(self, place: int, is_tagged: bool = False) -> Iterator[str]:
        """Lo mismo que `orders`, sin buscar ningún archivo, y con la carpeta donde corre cada una."""
        for order in self.orders(place, (), is_tagged):
            yield order
            yield from (f'cd "{as_variable(one)}"\n{order}' for one in sorted(self.folders))

    def orders(self, place: int, files: Container[str], is_tagged: bool = False) -> Iterator[str]:
        """Las órdenes que puede recibir la función que empieza ahí, como las lee una Terminal: con THE_FILE en el lugar de esos
        archivos, y con una variable en el de lo demás que no está escrito."""
        self.folders = set()  # donde puede correr
        names = self.names
        at = bisect_left(names.pieces.starts, place) if is_tagged else -1
        parts = [(at, names.after(at))] if is_tagged and names.opens(at) else self._received(place) or []
        if not parts:
            return
        for call in self._calls_with(parts) or [parts]:
            yield from self._orders_of(call, files, place)
        start, end = self._bare(*parts[0])
        for rest in names.rest_of(names.words[start]) if end - start == 1 and names.kinds[start] == NAME else ():
            yield from self._orders_of([rest[0], *parts[1:]], files, place, rest[1:])  # def run(*a): subprocess.run(a)

    def _orders_of(self, parts: List[Part], files: Container[str], place: int, more: Sequence[Part] = ()) -> Iterator[str]:
        """Las de una llamada. `more` es lo que sigue al programa, si no está en una lista."""
        names = self.names
        first, settings = parts[0], [one for one in parts[1:] if self._is_setting(one)]
        given = names.parts(first[0]) if names.words[first[0]] == "{" else []  # Bun.spawn({ cmd: […] })
        first = next(((start + 2, end) for start, end in given if names.words[start:start + 2] == ["cmd", ":"]), first)
        folders = self.folders = self._entered(place).union(*(self._folders(start, end, place) for start, end in settings))
        rest = [*more, *(self._items(parts[1]) if len(parts) > 1 and parts[1] not in settings else [])]
        for one in self._values_of(first):
            is_list = bool(rest or self._items(one))
            items = [*(self._items(one) or [one]), *rest]
            self.left -= WORD_COST * len(items)
            if self.left <= 0 or names.left <= 0 or len(items) > MAX_ITEMS:  # lo que falte no se sabe
                yield THE_FILE
                return
            if not is_list:
                texts = self._spelled(*one, place)
                self.left -= sum(map(len, texts)) // 4  # cada orden la lee entera otra vez
                if THE_FILE in texts:
                    self.is_cut = True
                    yield from self._by_word(one, files, folders, place)
                else:
                    yield from (_as_order(text, files, folders) for text in sorted(texts))
                continue
            words = [self._as_word(item, files, folders, place) for item in items]
            if self.is_cut and len(words[0]) == MAX_WAYS:
                yield THE_FILE  # el programa puede ser otro
            for index in range(max(map(len, words))):  # cada manera de escribir cada cosa, y no todas las mezclas
                line = [one[min(index, len(one) - 1)] for one in words]
                yield " ".join(f'"{word}"' if "$" in word else quote(word) for word in line)

    def _by_word(self, part: Part, files: Container[str], folders: Set[str], near: int) -> Iterator[str]:
        """Las órdenes, si son demasiadas para escribirlas todas: cada palabra que puede ser uno de esos archivos, con cada una
        de las que tiene antes."""
        text, inner = self._joined(*self._bare(*part)) or (UNKNOWN, [part])
        before: List[str] = []
        is_first = True  # si todo lo de antes puede estar vacío
        for word in WORDS.findall(text):
            size = word.count(UNKNOWN)
            ways, inner = sorted(self._all_of(word, inner[:size], near, 1)), inner[size:]
            self.left -= STEP * len(before)
            if self.left < 0:  # son demasiadas, y lo que falte no se sabe
                yield THE_FILE
                return
            if THE_FILE in ways or any(_is_one_of(one, files, folders) for one in ways):
                yield from (f"{one} {THE_FILE}" for one in ([""] if is_first else []) + before)
            is_end = word[-1] in ";&|(\n"
            before = [] if is_end else before + [as_variable(one) for one in ways if one]
            is_first = is_end or is_first and "" in ways

    def _entered(self, near: int) -> Set[str]:
        """Las carpetas donde entra el programa: process.chdir(a), y os.chdir(a)."""
        names = self.names
        return {folder for at in names.places.get("chdir", ()) if names.words[at + 1] == "(" for part in names.parts(at + 1)[:1]
                for folder in self._spelled(*part, near)}

    def _folders(self, start: int, end: int, near: int) -> Set[str]:
        """La carpeta donde corre: { cwd: a }."""
        words = self.names.words
        if not self.names.is_js:
            return self._spelled(start + 2, end, near) if words[start] == "cwd" else set()
        parts = self.names.parts(start) if words[start] == "{" else []
        return {path for begin, stop in parts if words[begin] == "cwd" for path in self._spelled(
            begin + 2 if words[begin + 1] == ":" else begin, stop, near)}

    def _as_word(self, part: Part, files: Container[str], folders: Set[str], near: int) -> List[str]:
        texts = sorted(self._spelled(*part, near))
        found = next((one for one in texts if _is_one_of(one, files, folders)), "")
        kinds = self.names.kinds[slice(*part)]
        if found or TEXT not in kinds and any(way in files for at, kind in enumerate(kinds, part[0]) if kind == NAME
                                              for way in self._spelled(at, at + 1, near)):
            return [THE_FILE]
        self.is_cut = self.is_cut or not files and len(texts) > MAX_WAYS
        return [*map(as_variable, texts[:1 if files else MAX_WAYS])] or ["${_}"]

    def _values_of(self, part: Part) -> Iterator[Part]:
        """Ese valor, y si es un nombre, también los que recibe, y cada cosa de las listas que recorre."""
        names = self.names
        waiting, seen = [part], set()
        for one in waiting:  # crece mientras se recorre
            for start, end in self._choices(*self._bare(*one)):
                yield start, end
                word = names.words[start]
                if end - start == 1 and names.kinds[start] == NAME and word not in seen and len(waiting) < MAX_VALUES:
                    seen.add(word)
                    waiting += ((given.start, given.end) for given in names.uses(word).given if given.how in ("=", "told"))
                    waiting += self._each_of(word)

    def _each_of(self, name: str) -> List[Part]:
        """Cada cosa de las listas que recorre: for (const a of ["b", "c"]), y también de las que tienen un nombre."""
        if name not in self.each:
            words, found = self.names.words, {}
            for one in self.names.uses(name).given:
                if one.how == "part" and (words[one.start - 1] in ("of", "in") or words[one.end + 1] in GIVES_EACH):
                    start, end = self._bare(one.start, one.end)
                    is_name = end - start == 1 and self.names.kinds[start] == NAME
                    found.update(dict.fromkeys(self._listed(words[start]) if is_name else self._items((start, end))))
            self.left -= STEP * len(found)
            self.each[name] = list(found)
        return self.each[name]

    def _listed(self, name: str) -> List[Part]:
        """Lo que hay en las listas que recibe un nombre."""
        if name not in self.lists:
            given = [one for one in self.names.uses(name).given if one.how in ("=", "told")]
            self.lists[name] = [item for one in given for item in self._items((one.start, one.end))]
        return self.lists[name]

    # --- Lo que puede decir un texto ---

    def _spelled(self, start: int, end: int, near: int, depth: int = 0) -> Set[str]:
        """Lo que puede decir un texto. Lo que no se ve queda como su código, entre dos marcas. Si es demasiado, también
        THE_FILE: puede ser cualquiera."""
        start, end = self._bare(start, end)
        if start >= end:
            return set()
        word = self.names.words[start]
        key = (start, end, near) if end - start > 1 else (word, 0, near if len(word) < 3 else 0)
        if key not in self.spelled:
            self.left -= STEP
            if depth > MAX_DEPTH or self.left < 0 or self.names.left < 0:
                return {THE_FILE}
            self.spelled[key] = set()  # mientras se busca
            found = self._spell(start, end, near, depth)
            self.spelled[key] = found if len(found) <= MAX_SPELLED else {*sorted(found)[:MAX_SPELLED], THE_FILE}
        return self.spelled[key]

    def _spell(self, start: int, end: int, near: int, depth: int) -> Set[str]:
        names, words = self.names, self.names.words
        choices = self._choices(start, end)
        if len(choices) > 1:
            return {text for one in choices for text in self._spelled(*one, near, depth + 1)}
        joined = self._joined(start, end)
        if joined:
            return self._all_of(joined[0], joined[1], near, depth)
        symbol = "\ue002" + " ".join(words[start:end]) + "\ue003"
        if self._is_this_one(start, end):
            return {"node" if names.is_js else "python3"}
        if names.kinds[start] == TEXT and self._is_split(start, end):  # "ls -l".split()
            return {words[start].strip("\"'")}
        if end - start == 1 and names.kinds[start] == NAME:
            given = [one for one in names.uses(words[start]).given if one.how in ("=", "told")]
            self.left -= len(given)
            if len(words[start]) < 3:  # en un archivo compactado, «e» es otra cosa en cada parte
                given = [one for one in given if abs(names.pieces.starts[one.start] - near) <= SHORT] or given
            each = self._each_of(words[start])
            self.left -= len(each)
            return {symbol}.union(*(self._spelled(one.start, one.end, near, depth + 1) for one in given),
                                  *(self._spelled(*one, near, depth + 1) for one in each))
        cuts = [one for one in names.level(start, end) if words[one] == "/" and names.kinds[one] == MARK and not names.is_js]
        if cuts:  # Path(a) / "b"
            pieces = [*zip([start, *(one + 1 for one in cuts)], [*cuts, end])]
            return {symbol} | self._all_of("/".join([UNKNOWN] * len(pieces)), pieces, near, depth)
        if words[end - 1] == ")" and names.after(names.mates[end - 1]) == end:
            group = names.mates[end - 1]
            parts, name = names.parts(group), words[group - 1]
            if name in ("join", "resolve", "joinpath") and parts:
                begin = [(start, group - 2)] if name == "joinpath" else []
                return {symbol} | self._all_of("/".join([UNKNOWN] * len(begin + parts)), begin + parts, near, depth)
            if name in ("str", "String", "Path", "fspath", "normalize", "abspath", "quote") and len(parts) == 1:
                return {symbol} | self._spelled(*parts[0], near, depth + 1)
            if name in ("toString", "as_posix", "resolve", "absolute") and words[group - 2] == ".":
                return {symbol} | self._spelled(start, group - 2, near, depth + 1)
            answers = self._answers(name)
            self.left -= len(answers)
            return {symbol}.union(*(self._spelled(*one, near, depth + 1) for one in answers))
        return {symbol}

    def _answers(self, name: str) -> List[Part]:
        """Lo que devuelven las funciones de este archivo que se llaman así."""
        if name in self.answers:
            return self.answers[name]
        names, needs = self.names, []
        for start in names.defined(name):
            after = names.after(start)
            if names.is_js and names.words[after] == "=>" and names.words[after + 1] != "{":
                needs.append(Value(after + 1, names.end_of(after + 1)))
            else:
                body = (start, names.end_of_body(after)) if names.is_js else (start - 2, start)
                needs += self._returns(*body, "code") or ()
        self.answers[name] = [(one.start, one.end) for one in needs]
        return self.answers[name]

    def _all_of(self, text: str, inner: List[Part], near: int, depth: int) -> Set[str]:
        """Un texto con marcas, con cada cosa que puede ir en ellas."""
        done, is_whole = {""}, True
        pieces = text.split(UNKNOWN)
        for index, piece in enumerate(pieces):
            self.left -= sum(map(len, done)) // COPIED  # con cada cosa que se agrega, el texto se copia entero
            if self.left < 0:
                return {THE_FILE}
            done = {one + piece for one in done}
            if index < len(inner):
                more = sorted(self._spelled(*inner[index], near, depth + 1)) or ["\ue002\ue003"]
                is_whole = is_whole and len(done) * len(more) <= MAX_SPELLED
                done = set(sorted(one + other for one in done for other in more)[:MAX_SPELLED])
        return done if is_whole else {*done, THE_FILE}


def as_variable(text: str) -> str:
    """Un texto, con una variable en cada lugar que no se ve. Lo mismo es siempre la misma."""
    return SYMBOL.sub(lambda one: f"${{_{crc32(one[0].encode('utf-8', 'replace')):x}}}", text)


def _is_one_of(text: str, files: Container[str], folders: Set[str]) -> bool:
    """Si esa ruta es la de uno de esos archivos, también desde la carpeta donde corre."""
    if not text or ANY_FILE in files and ("/" in text or "." in text):
        return bool(text)
    return any(normpath(one) in files for one in (text, *(f"{folder}/{text}" for folder in folders if text[0] != "/")))


def _as_order(text: str, files: Container[str], folders: Set[str]) -> str:
    """Una orden, con THE_FILE donde dice uno de esos archivos."""
    words = re.split("((?:[^\\s\"';&|<>()\ue002]|\ue002[^\ue003]*\ue003)+)", unescaped(text))
    return "".join(THE_FILE if _is_one_of(one, files, folders) and one.strip() else as_variable(one) for one in words)
