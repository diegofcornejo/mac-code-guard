"""Qué recibe cada nombre en el código de un archivo, y si eso es todo lo que recibe.

Cada vez que aparece un nombre tiene que ser de una de las formas que se entienden aquí. Son pocas a propósito, y ninguna otra
se salta: con una sola que no se entienda ya no se sabe qué tiene ese nombre, porque ahí puede recibir lo que se descargó. Eso
se dice siempre igual: NOT_KNOWN.

Estas son las formas, con lo que recibe «a» en cada una. El título es el `Given.how` con el que queda. Las pruebas leen esta
lista, y cada ejemplo tiene que seguir siendo de su título.

=
    js  const a = b · let a: string = b · a ||= b
    py  a = b · a: str = b · (a := b)
told
    js  function f(a) {} f(b) · const f = a => 1; f(b) · const f = function (a) {}; f(b)
    py  def f(a): pass; f(b) · def f(a): pass; f(a=b) · f = lambda a: 1; f(b)
part
    js  const [a] = b · const { ...a } = b · for (const a of b) c · b.map(a => 1) · a.c = b · a["c"] = b · a.push(...b)
    js  Object.assign(a, b)
    py  a, c = b · for a in b: pass · with b as a: pass · a.c = b · a["c"] = b · a.extend(b) · a.update(b)
pushed
    js  a.push(b) · function f(...a) {} f(b)
    py  a.append(b) · def f(*a): pass; f(b)
placed
    js  a.unshift(b) · a.set(c, b)
    py  a.insert(0, b) · a.setdefault(c, b)
more
    js  a += b
    py  a += b
function
    js  function a() {}
    py  def a(): pass
module
    js  import a from "fs" · const { a } = require("fs")
    py  import a · import os as a · from os import path as a
Nada: ahí solo se usa, o es como se llama algo de un objeto
    js  c(a) · typeof a · ({ a: b }) · type a = b · b.map((c, a) => 1)
    py  c(a) · del a · global a
NOT_KNOWN
    js  class a {} · enum a {} · try {} catch (a) {} · c(a => 1) · function f(a = b) {} · function f(a) { arguments } f(b)
    py  class a: pass · except c as a: pass · match b: case {"c": a}: pass · map(lambda a: 1, b) · def f(a=b): pass
"""
import os
import re
import sys
from typing import Dict, Iterator, List, NamedTuple, Optional, Set, Tuple

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE]

from pieces import CONDITIONS, LINE, MARK, NAME, NUMBER, PATTERN, TEXT, Pieces  # noqa: E402

MAX_LOOKED = 3_000_000  # cosas que se miran en un archivo. Al pasarse no se sabe, y se dice
MAX_TYPE = 200  # las que tiene un tipo de TypeScript, entre un nombre y su valor

Part = Tuple[int, int]  # dónde empieza algo, y dónde termina
NOT_KNOWN = None  # lo que contesta quien lee algo que no entiende. Una lista vacía es otra cosa: ahí no hay nada más que mirar


class TooMany(Exception):
    """Hay más que mirar que MAX_LOOKED. Lo que falta no se sabe, y quien preguntó no puede seguir como si nada."""


# Palabras que no pueden ser un nombre
JS_WORDS = frozenset(
    "const var function return new default true false null import if else for while do switch case catch try finally throw "
    "typeof instanceof in class extends super this delete void export break continue debugger with enum yield await let "
    "static".split())
PY_WORDS = frozenset(
    "None True False import from as with if elif else for while in is not and or def class lambda return yield await async try "
    "except finally raise pass break continue del global nonlocal assert".split())
VALUES = frozenset("true false null this super None True False".split())  # y estas son un valor
GLOBALS = frozenset("globalThis window global self".split())  # donde JavaScript guarda los nombres que nadie declaró
NOT_GROUPS = frozenset("if while for with switch catch await function".split())  # lo que sigue no es un valor entre paréntesis
DECLARES = ("const", "let", "var")
EQUALS = frozenset("=== !== == != is".split())
MODIFIERS = frozenset("private public protected readonly override".split())
CHANGES = frozenset("+= -= *= /= %= **= &= |= ^= <<= >>= >>>= //= @=".split())
CHOOSES = frozenset(("||=", "??=", "&&="))
STARTS = frozenset(("!", "~", "++", "--", "@", "{"))  # después de un valor y en otra línea, empiezan otra instrucción
GOES_ON = frozenset("in instanceof of as satisfies".split())
ADDS = frozenset("push append add extend write".split())
CALLS_THEM = frozenset("__setitem__ __iadd__ __ior__ pop reverse sort".split())  # y estas, si las llama otra función
PLACES = frozenset("unshift splice insert set setdefault update fill".split())  # y estos pueden cambiar lo primero
# Lo que cada una le da a la función que recibe es algo de la lista
GIVES_EACH = frozenset("map filter forEach some every find findLast findIndex flatMap".split())
OF_NODE = re.compile(r"(?:node:)?(path|os|fs|url|util|module|process|crypto|child_process)(?:/(posix|win32|promises))?")
SETTINGS = frozenset(  # de lo que recibe la función que corre una orden
    "shell executable execPath execArgv input cmd cwd stdin stdio env NODE_OPTIONS".split())
HARMLESS = frozenset("env environ exitCode stdout stderr".split())  # lo de Node y de Python que nunca se cree
FIXED = frozenset("execPath executable argv0 platform".split())  # y lo que sí
# De estos solo importa si se escribe otro con el mismo nombre
TYPES = frozenset(
    "URL String Number Boolean Date RegExp Set Map str int float bool list tuple dict set len repr sorted".split())
SCALARS = frozenset("__dirname __filename __file__ __name__ undefined NaN Infinity".split())  # nadie los cambia por dentro
KEEPS = frozenset("staticmethod classmethod property contextmanager cache lru_cache cached_property wraps override".split())


class Given(NamedTuple):
    """Algo que recibe un nombre."""
    # "=": todo eso. "told": lo mismo, con una llamada. "part": algo de adentro. "pushed": se agrega a lo que tenía. "placed":
    # lo mismo, en cualquier lugar. "more": «+=». "function": es una función. "module": es algo de Node o de Python
    how: str
    start: int = 0
    end: int = 0
    name: str = ""  # de algo de Node o de Python, cómo se llama: "path.join". Vacío si es de otro archivo o de un paquete


class Uses(NamedTuple):
    """Lo que se ve de un nombre en todo el archivo."""
    given: List[Given]
    reads: List[int]  # dónde se usa sin darle nada
    is_all: bool  # si se entendió cada vez que aparece
    is_declared: bool  # si no puede ser el de afuera


class Function(NamedTuple):
    start: int
    names: List[int]  # dónde están los nombres que tiene


NOBODY = Uses([], [], False, False)


class Names:
    def __init__(self, pieces: Pieces) -> None:
        self.pieces, self.is_js = pieces, pieces.is_js
        self.words, self.kinds, self.mates = pieces.words, pieces.kinds, pieces.mates
        self.inside, self.breaks = pieces.inside, pieces.breaks
        self.reserved = JS_WORDS if self.is_js else PY_WORDS
        self.left = MAX_LOOKED
        self.places: Dict[str, List[int]] = {}
        self.written: Set[str] = set()  # lo que dicen los textos cortos: a["b"]
        self.asked: Set[str] = set()  # y los que se le piden a algo: "b"
        self.quoted: Dict[str, List[int]] = {}  # dónde está cada uno de SETTINGS que se escribió entre comillas
        self.has_computed = False  # si llama a algo que no dice cuál es: a[b](c)
        for at, word in enumerate(self.words):
            if self.kinds[at] == NAME:
                self.places.setdefault(word, []).append(at)
            elif self.kinds[at] == TEXT and len(word) < 99:
                self.written.add(word.strip("\"'"))
                if word.strip("\"'") in SETTINGS:
                    self.quoted.setdefault(word.strip("\"'"), []).append(at)
            elif word == "[" and self.mates[at] > at and self.is_value(at - 1):
                self.has_computed = self.has_computed or self.words[self.mates[at] + 1] in ("(", "`", "?.")
                if self.mates[at] == at + 2:
                    self.asked.add(self.words[at + 1].strip("\"'`"))
        self.imported: Dict[int, Given] = {}
        for at in self.places.get("import", ()):
            (self._import_js if self.is_js else self._import_py)(at)
        self.cache: Dict[str, Uses] = {}
        self.modules: Dict[str, str] = {}
        self.calls: Dict[int, Optional[List[List[Part]]]] = {}
        # De cada nombre se busca una sola vez: un archivo puede preguntar lo mismo en miles de lugares
        self.functions: Dict[str, List[int]] = {}
        self.writes: Dict[str, List[Part]] = {}
        self.owns: Dict[str, bool] = {}
        self.rests: Dict[str, List[List[Part]]] = {}

    # --- Dónde termina cada cosa ---

    def opens(self, at: int) -> bool:
        return self.mates[at] > at

    def spend(self, size: int) -> None:
        self.left -= size
        if self.left < 0:
            raise TooMany

    def after(self, at: int) -> int:
        """Lo que sigue a eso, o a todo lo que abre. Casi todo lo que recorre el código pasa por aquí, y aquí se cuenta."""
        self.left -= 1
        if self.left < 0:
            raise TooMany
        return (self.mates[at] if self.mates[at] > at else at) + 1

    def is_value(self, at: int) -> bool:
        """Si ahí termina un valor: lo que sigue puede llamarlo, o pedirle algo."""
        if at < 0 or self.kinds[at] == LINE:
            return False
        if self.kinds[at] == NAME:
            return self.words[at] in VALUES or self.words[at] not in self.reserved or self.words[at - 1] in (".", "?.")
        if self.words[at] == ")" and self.mates[at] > 0 and self.words[self.mates[at] - 1] in CONDITIONS:
            return False
        return self.kinds[at] in (TEXT, NUMBER, PATTERN) or 0 <= self.mates[at] < at

    def end_of(self, at: int, limit: int = -1) -> int:
        """Dónde termina el valor que empieza ahí."""
        words, start, asked = self.words, at, 0
        limit = len(words) - 1 if limit < 0 else limit
        while at < limit:
            word, kind = words[at], self.kinds[at]
            if kind == LINE or self.is_js and at > start and self.breaks[at] and self._begins(at) and self.is_value(at - 1):
                break
            if kind == MARK:
                if word in (",", ";") or 0 <= self.mates[at] < at:
                    break
                if word == ":":
                    if not asked:
                        break
                    asked -= 1
                asked += word == "?"
            asked += word == "lambda" and not self.is_js
            at = self.after(at)
        return min(at, limit)

    def _begins(self, at: int) -> bool:
        """Si, en otra línea, eso no puede seguir al valor de antes."""
        if self.kinds[at] == NAME:
            return self.words[at] not in GOES_ON
        return self.kinds[at] in (TEXT, NUMBER, PATTERN) or self.words[at] in STARTS

    def parts(self, group: int) -> List[Part]:
        """Lo que hay entre las comas de lo que abre ahí."""
        parts, start, at, last = [], group + 1, group + 1, self.mates[group]
        while at < last:
            if self.words[at] == "," and self.kinds[at] == MARK:
                parts.append((start, at))
                start = at + 1
            at = self.after(at)
        return [one for one in [*parts, (start, last)] if one[0] < one[1]]

    def level(self, start: int, end: int) -> Iterator[int]:
        """Lo que hay ahí, sin entrar en lo que abre."""
        while start < end:
            yield start
            start = self.after(start)

    def chain(self, at: int) -> Tuple[int, str]:
        """Dónde termina a.b["c"].d, desde lo que sigue a «a», y lo último que se le pide."""
        last = ""
        while True:
            if self.words[at] in (".", "?.") and self.kinds[at + 1] == NAME:
                last, at = self.words[at + 1], at + 2
            elif self.words[at] == "?." and self.words[at + 1] == "[":
                last, at = "[", self.after(at + 1)
            elif self.words[at] == "[" and self.opens(at) and not self.breaks[at]:
                last, at = "[", self.after(at)
            elif self.words[at] == "!" and self.is_js and self.words[at + 1] in (".", "[", "="):
                at += 1
            else:
                return at, last

    def start_of(self, end: int) -> int:
        """Dónde empieza el valor que termina justo antes de ese lugar: a.b(c), "a", [b]."""
        at = end
        while at > 0 and self.is_value(at - 1):
            at = self.mates[at - 1] if 0 <= self.mates[at - 1] < at - 1 else at - 1
            if self.words[at] not in ("(", "[") or not self.is_value(at - 1):
                if self.words[at - 1] not in (".", "?."):
                    break
                at -= 1
        return at

    # --- Lo que viene de otro archivo ---

    def _import_js(self, at: int) -> None:
        """import a, { b as c } from "d", y import * as a from "b"."""
        if self.words[at + 1] in ("(", ".") or self.words[at - 1] in (".", "?."):
            return
        names: List[Tuple[int, str]] = []
        place = at + 1
        while place < len(self.words) - 1 and self.words[place] not in (";", "import") and self.kinds[place] != TEXT:
            if self.words[place] == "{":
                for start, end in self.parts(place):
                    start += self.words[start] == "type" and end - start > 1
                    names.append((end - 1, "" if self.words[start] == "default" else self.words[start]))
            elif self.kinds[place] == NAME and self.words[place] not in ("from", "as", "type"):
                names.append((place, ""))
            place = self.after(place)
        found = OF_NODE.fullmatch(self.words[place].strip("\"'")) if self.kinds[place] == TEXT else None
        for name, member in names:
            self.imported[name] = Given("module", name=_named(found, member))

    def _import_py(self, at: int) -> None:
        """import a.b as c, d, y from a import b as c."""
        start = self._statement(at)
        origin = "".join(self.words[start + 1:at]) if self.words[start] == "from" else ""
        first = at + 1
        parts = self.parts(first) if self.words[first] == "(" else []
        while not parts or parts[-1][1] < self.end_of(first) + 1 and self.words[parts[-1][1]] == ",":
            begin = parts[-1][1] + 1 if parts else first
            end = self.end_of(begin)
            if end <= begin:
                break
            parts.append((begin, end))
            first = begin
        for begin, end in parts:
            renamed = end - begin > 2 and self.words[end - 2] == "as"
            whole = "".join(self.words[begin:end - 2 if renamed else end])
            name = f"{origin}.{whole}" if origin else whole if renamed else self.words[begin]
            self.imported[end - 1 if renamed else begin] = Given("module", name="" if name[:1] == "." else name)

    def module_in(self, start: int, end: int) -> str:
        """Qué parte de Node o de Python es ese valor: require("path").join, o path.join. Vacío si no es de ahí."""
        start += self.words[start] == "await"
        if end <= start or self.kinds[start] != NAME:
            return ""
        at = start + 1
        if self.words[start] in ("require", "import") and self.is_js and self.words[at] == "(":
            found = OF_NODE.fullmatch(self.words[at + 1].strip("\"'")) if self.mates[at] == at + 2 else None
            if not found or self.words[start] == "require" and not self.is_require():
                return ""
            name, at = _named(found, ""), at + 3
        else:
            name = self.module(self.words[start])
        while name and at < end:
            if self.words[at] != "." or at + 1 >= end or self.written_to(self.words[at + 1]):
                return ""
            name, at = f"{name}.{self.words[at + 1]}", at + 2
        return name

    def is_require(self) -> bool:
        given = self.uses("require")
        return given.is_all and all(
            one.how == "=" and "createRequire" in self.words[one.start:one.start + 3] for one in given.given)

    def module(self, name: str) -> str:
        """Lo mismo, de un nombre."""
        if name not in self.modules or self.cache.get(name) is NOBODY:
            self.modules[name] = self._module(name)
        return self.modules[name]

    def _module(self, name: str) -> str:
        uses = self.uses(name)
        self.spend(len(uses.given) + len(uses.reads))
        given = [one for one in uses.given if one.how in ("=", "told", "module") or one.name not in HARMLESS and (
            one.how == "part" or one.name != "path")]  # sys.path.insert(0, a)
        if not uses.is_all or len({one.how for one in given}) > 1 or name not in SCALARS | TYPES and not all(
                self.words[at + 1] in (".", "?.", "(") or self.is_only_seen(at) for at in uses.reads):
            return ""
        if not given:
            return "" if uses.is_declared or name in self.reserved else name
        found = {one.name if one.how == "module" else self.module_in(one.start, one.end) if one.how == "=" and (
            self.words[one.start] != name) else "" for one in given}
        return found.pop() if len(found) == 1 else ""

    def is_only_seen(self, at: int) -> bool:
        """Si ahí nadie puede cambiar algo de «process»: const { env } = process, const p = process, once(process, "exit")."""
        words, group = self.words, self.inside[at]
        if words[at - 1] == "typeof":
            return True
        if words[at - 1] == "=":
            other = self.uses(words[at - 2]) if self.kinds[at - 2] == NAME and words[at - 3] in DECLARES else None
            return words[at - 2] == "}" or other is not None and other.is_all and len(other.given) == 1 and all(
                words[one + 1] == "." for one in other.reads)
        if words[at - 1] != "(" or words[at + 1] != ",":
            return False
        rest = range(at + 1, self.mates[group])  # todo escrito: no recibe nada de este archivo
        return all(self.kinds[one] in (TEXT, NUMBER) or words[one] in (",", "[", "]") for one in rest) and not any(
            words[one].strip("\"'") in FIXED for one in rest)

    # --- Qué recibe cada nombre ---

    def uses(self, name: str) -> Uses:
        if name not in self.cache:
            self.cache[name] = NOBODY  # mientras se busca
            self.cache[name] = self._look_for(name)
        return self.cache[name]

    def _look_for(self, name: str) -> Uses:
        given: List[Given] = []
        reads: List[int] = []
        members: List[int] = []
        is_all, is_declared = True, False
        for at in self.places.get(name, ()):
            self.spend(5)
            if at in self.imported:
                given.append(self.imported[at])
                is_declared = True
                continue
            if self.words[at - 1] in (".", "?.") and not (
                    self.is_js and self.words[at - 2] in GLOBALS and self.words[at - 3] not in (".", "?.")):
                members.append(at)
                continue
            if self.is_js and self.is_key(at):
                continue
            found = self._use_js(at) if self.is_js else self._use_py(at)
            if found is NOT_KNOWN:
                is_all = False
                continue
            is_declared = is_declared or self.words[at - 1] in DECLARES or any(one.how == "told" for one in found)
            given += found
            if not found:
                reads.append(at)
        if self.is_js and not is_declared:  # puede ser el de afuera, y ese también se cambia con this.a = b
            is_all = is_all and not any(self.words[at + 1] == "=" for at in members)
        return Uses(given, reads, is_all, is_declared)

    def is_key(self, at: int) -> bool:
        """Si ahí solo es como se llama algo de un objeto, o de un tipo: { a: b }, { a?: string }."""
        words, after = self.words, at + 1 + (self.words[at + 1] == "?")
        return words[after] == ":" and words[at - 1] in ("{", ",", ";", "}") and self.inside[at] >= 0 and (
            words[self.inside[at]] == "{") and words[self._after_type(after)] != "="

    def written_to(self, member: str) -> List[Part]:
        """Lo que se le da a algo que se llama así, sea de quien sea: a.b = c."""
        if member not in self.writes:
            self.writes[member] = [
                (at + 2, self.end_of(at + 2)) for at in self.places.get(member, ()) if self.words[at - 1] in (".", "?.") and (
                    self.words[at + 1] == "=" or self.words[at + 1] in CHANGES or self.words[at + 1] in CHOOSES)]
        return self.writes[member]

    def is_own(self, name: str) -> bool:
        """Si es una función o una clase que se escribe en este archivo."""
        if name not in self.owns:
            self.owns[name] = any(self.words[at - 1] in ("function", "class") or self.words[at + 1] == "=" and (
                self.words[at + 2] in ("function", "class")) for at in self.places.get(name, ()))
        return self.owns[name]

    def defined(self, name: str) -> List[int]:
        """Dónde empieza lo que recibe cada función de este archivo que se llama así: el paréntesis, o el nombre en a => …"""
        if name in self.functions:
            return self.functions[name]
        words, found = self.words, self.functions.setdefault(name, [])
        for one in self.places.get(name, ()):
            start = one + 2 if words[one + 1] in ("=", ":") and self.is_js else -1
            if words[one + 1] == "(" and (
                    words[one - 1] in ("function", "def", "*") or self.is_js and self.function_of(one + 1)):
                start = one + 1
            start += start > one + 1 and words[start] == "async"
            if start > one + 1 and words[start] == "function":
                group = next((place for place in range(start, len(words)) if words[place] == "("), len(words))
                self.spend(group - start)
                start = group if group < len(words) else start
            if start > one + 1 and words[start + 1] == "=>" or start > 0 and words[start] == "(" and (
                    not self.is_js or self.function_of(start)):
                found.append(start)
        return found

    def told_as(self, at: int) -> Optional[List[int]]:
        """Dónde está el nombre con el que recibe algo la función a la que se le da ahí, si se escribe en este archivo. Vacío si
        no se escribe aquí, y NOT_KNOWN si no se sabe cuál es."""
        words, group = self.words, self.inside[at]
        found: List[int] = []
        for start in self.defined(words[group - 1]):
            parts = self.parts(start) if words[start] == "(" else [(start, start + 1)]
            index = next((number for number, (first, last) in enumerate(self.parts(group)) if first <= at < last), len(parts))
            index += not self.is_js and words[group - 2] == "." and bool(parts) and words[parts[0][0]] in ("self", "cls")
            if index >= len(parts) or self.kinds[parts[index][0]] != NAME or not self.is_js and words[at - 1] == "=":
                return NOT_KNOWN
            found.append(parts[index][0])
        return found

    def _value(self, how: str, start: int, end: int = 0, key: str = "") -> Given:
        """Lo que recibe con un «=». De const { a: b } = c, `key` es «a»."""
        end = end or self.end_of(start)
        name = self.module_in(start, end) if key else ""
        return Given("module", name=f"{name}.{key}") if name else Given(how, start, end)

    def _grows(self, at: int, end: int, last: str) -> Optional[List[Given]]:
        """a.push(b), y a.b.c = d. None si no es nada de eso."""
        word, member = self.words[end], self.words[at + 2] if self.words[at + 1] == "." else ""
        group = self.inside[at]
        if self.is_js and word in ("of", "in") and group >= 0 and self.words[group - 1] in ("for", "await"):  # for (a.b of c)
            return [Given("part", end + 1, self.mates[group], member)]
        if word == "=" or word in CHANGES or word in CHOOSES:
            return [Given("part", end + 1, self.end_of(end + 1), member)]
        if word == "(" and self.kinds[end] == MARK and (last in ADDS or last in PLACES):
            how = "pushed" if last in ADDS else "placed"
            spread = ("...", "*", "**")
            return [
                Given("part", start + (self.words[start] in spread), stop, member) if (
                    self.words[start] in spread or last in ("extend", "update")) else
                Given(how, start, stop, member) for start, stop in self.parts(end)]
        return None

    # --- En JavaScript ---

    def _use_js(self, at: int) -> Optional[List[Given]]:
        """Lo que recibe el nombre que está ahí. Vacío si solo se usa, y NOT_KNOWN si no se entiende."""
        words = self.words
        before, after = words[at - 1], words[at + 1]
        opener = words[self.inside[at]] if self.inside[at] >= 0 else ""
        if after == ":" and before in ("{", ",", ";", "}") and opener in ("{", ""):  # { a: b }, y también let c, a: string = b
            stop = self._after_type(at + 1)
            return [self._value("=", stop + 1)] if words[stop] == "=" else []
        if before == "function" or before == "*" and words[at - 2] == "function":
            return [Given("function", at - 1, self.end_of_body(self.after(at + 1)) if self.opens(at + 1) else at)]
        if before in ("class", "enum", "namespace") or before == "catch":
            return NOT_KNOWN
        if before in ("interface", "type") and not self.breaks[at] and not self.pieces.has_tags:
            return []
        if after == "=>":
            return self._told(at, at, True)
        found = self._targets(at)
        if found is NOT_KNOWN or found:
            return found
        if self.function_of(at + 1) if after == "(" else None:  # { a(b) {…} }
            return []
        if after in CHANGES:
            return [Given("more", at + 2, self.end_of(at + 2))]
        if after in CHOOSES:
            return [Given("=", at + 2, self.end_of(at + 2))]
        end, last = self.chain(at + 1)
        if words[end] == "(" and last == "" and before == "." and words[at - 2] in GLOBALS:
            return []
        grown = self._grows(at, end, last) if end > at + 1 else None
        if grown is not None:
            return grown
        group = self.inside[at]
        if opener == "(" and before == "(" and words[group - 1] == "assign" and after == ",":  # Object.assign(a, b)
            return [Given("part", *one) for one in self.parts(group)[1:]]
        return []

    def _after_type(self, at: int) -> int:
        """Lo que sigue a «: string». Si eso no era un tipo de algo que recibe un valor, el mismo lugar."""
        if self.words[at] != ":":
            return at
        for place in self.level(at + 1, min(len(self.words) - 1, at + MAX_TYPE)):
            if self.words[place] == "=":
                return place
            if self.words[place] in (",", ";", "?") or 0 <= self.mates[place] < place or (
                    self.breaks[place] and self._begins(place)):
                break
        return at

    def _targets(self, at: int) -> Optional[List[Given]]:
        """Lo que recibe un nombre por el lugar en el que está: a = b, { a } = b, for (const a of b) y function c(a) {}."""
        words = self.words
        given: List[Given] = []
        name, key, how = at, "", "="
        while True:
            stop = self._after_type(self.after(at))
            if words[stop] == "=" and self.kinds[stop] == MARK or at != name and words[stop] in CHOOSES:
                given.append(self._value(how, stop + 1, key=key))
            elif at != name and words[stop] in CHANGES:
                given.append(Given("more", stop + 1, self.end_of(stop + 1)))
            group = self.inside[at]
            if words[stop] in ("of", "in") and group >= 0 and words[group - 1] in ("for", "await"):
                return [*given, Given("part", stop + 1, self.mates[group])]
            if group < 0:
                return given
            if words[group] == "(" and words[group - 1] not in NOT_GROUPS and not self.is_value(group - 1) and not (
                    self.function_of(group)):  # (a) = b, y (a as any) = b
                at = group
                continue
            first = at - (words[at - 1] in ("...", "*"))
            key = "" if first < at or how != "=" else words[at]
            if words[first - 1] == ":" and words[group] == "{" and self.is_value(first - 2):
                first = self.mates[first - 2] if words[first - 2] == "]" else first - 2
                key = words[first] if self.kinds[first] == NAME and key else ""
            while words[first - 1] in MODIFIERS:
                first -= 1
            if first - 1 != group and words[first - 1] != ",":
                return given
            if words[group] == "(":
                if words[group - 1] == "catch":
                    return NOT_KNOWN
                if not self.function_of(group):
                    return given
                told = self._told(group, name, how == "=")
                return NOT_KNOWN if told is NOT_KNOWN else given + told
            if words[group] not in ("[", "{") or words[group] == "[" and self._is_index(group):
                return given
            if words[group] == "[" and words[group - 1] == "}" and words[self.after(group)] == "=":
                return NOT_KNOWN  # puede ser {…}[a] = b, o dos instrucciones
            at, how = group, "part"

    def _is_index(self, group: int) -> bool:
        return self.is_value(group - 1) and self.words[group - 1] != "}" or self.words[group - 1] == "?."

    def function_of(self, group: int) -> Optional[Function]:
        """La función que recibe lo que hay en ese paréntesis. None si no es de una."""
        words, before = self.words, group - 1
        if not self.is_js:
            return Function(group - 2, [before]) if words[group - 2] == "def" else None
        if words[before] in CONDITIONS or words[before] in ("catch", "switch"):
            return None
        after = self.after(group)
        if words[after] == ":":  # (a): string => …
            after = next((one for one in self.level(after + 1, min(len(words) - 1, after + MAX_TYPE)) if words[one] in (
                "=>", ";", ",", "=", "?") or words[one] == "{" and words[one - 1] not in (":", "|", "&", "<", ",")), after)
        named = before if self.kinds[before] == NAME and words[before] not in ("function", "async") else -1
        start = before - (named >= 0)
        start -= words[start] == "*"
        if words[start] == "function":
            start -= words[start - 1] == "async"
            return Function(start, [*([named] if named >= 0 else []), *self._owner(start)])
        if words[after] == "=>":
            start = group
            if words[start - 1] == ">":  # <T>(a: T) => …
                while start > 0 and words[start] != "<":
                    self.spend(1)
                    start -= 1
            start -= words[start - 1] == "async"
            return Function(start, self._owner(start))
        if words[after] == "{" and not self.breaks[after] and self.is_value(before) and (
                words[before - 1] not in (".", "?.", "new")):
            return Function(before, [named] if named >= 0 else [])
        return None

    def end_of_body(self, at: int) -> int:
        """Dónde termina una función de JavaScript, desde lo que sigue a lo que recibe."""
        near = self.level(at, min(len(self.words) - 1, at + MAX_TYPE))
        body = next((one for one in near if self.words[one] in ("=>", "{")), at)
        return self.end_of(body + 1) if self.words[body] == "=>" else self.after(body)

    def _owner(self, start: int) -> List[int]:
        """El nombre que recibe la función que empieza ahí: a = (b) => …, y { a: (b) => … }."""
        at = start - 2
        if self.words[start - 1] not in ("=", ":"):
            return []
        has_type = self.words[start - 1] == "=" and self.words[at - 1] not in DECLARES
        for _ in range(MAX_TYPE if has_type else 0):  # a: b<c> = (d) => …
            if self.words[at] in (";", ",", "=", "") or self.kinds[at] == LINE:
                at = start - 2
                break
            if self.words[at] == ":":
                at -= 1
                break
            at = (self.mates[at] if 0 <= self.mates[at] < at else at) - 1
        else:
            at = start - 2
        return [at] if self.kinds[at] == NAME else []

    def _told(self, group: int, name: int, is_whole: bool) -> Optional[List[Given]]:
        """Lo que recibe con cada llamada un nombre de una función. NOT_KNOWN si alguna no se ve."""
        is_alone = group == name  # a => …
        found = Function(name - (self.words[name - 1] == "async"), self._owner(name - (self.words[name - 1] == "async"))
                         ) if is_alone else self.function_of(group)
        parts = [(name, name + 1)] if is_alone else self.parts(group)
        parts = [one for one in parts if self.words[one[0]] not in ("this", "/")]
        index = next((number for number, one in enumerate(parts) if one[0] <= name < one[1]), -1)
        if not found or index < 0 or self.is_js and any(
                name < at < self.end_of_body(self.after(group)) for at in self.places.get("arguments", ())):
            return NOT_KNOWN
        rest = self.words[parts[index][0]]
        if not found.names:
            return self._told_each(found.start, index) if is_whole and rest != "..." else NOT_KNOWN
        calls = self.calls_of(found)
        if not calls or rest == "**" and any(self.words[start] in ("*", "**") for call in calls for start, _ in call):
            return NOT_KNOWN
        given = [Given("=", name, name)] if rest == "**" else []  # vacío, si nadie le da nada
        for call in calls:
            place = index
            if any(self.words[start] in ("...", "*", "**") for start, _ in call[:place + 1]) or not self.is_js and any(
                    self.words[start] == "**" for start, _ in call):
                return NOT_KNOWN
            named = [one for one in call if not self.is_js and self.words[one[0] + 1] == "=" and self.kinds[one[0]] == NAME]
            placed = [one for one in call if one not in named]
            if rest == "**":  # lo que se le da por su nombre, y no es ninguno de los que la función escribe
                own = {self.words[start] for start, _ in parts}
                given += (Given("part", start + 2, end, self.words[start]) for start, end in named
                          if self.words[start] not in own)
                continue
            if rest in ("...", "*"):
                given += (Given("pushed", *one) for one in placed[place:])
                continue
            told = [(start + 2, end) for start, end in named if self.words[start] == self.words[parts[index][0]]]
            given += (Given("told" if is_whole else "part", *one) for one in told or placed[place:place + 1])
        return given

    def _told_each(self, start: int, index: int) -> Optional[List[Given]]:
        """De una función sin nombre se sabe si es la de a.map((b) => …)."""
        group = self.inside[start]
        if group < 0 or self.words[group] != "(" or start != group + 1 or self.words[group - 1] not in GIVES_EACH or (
                self.words[group - 2] not in (".", "?.")) or index > 1:
            return NOT_KNOWN
        at = self.start_of(group - 2)
        return [Given("part", at, group - 2)] if index == 0 and at < group - 2 else [] if index else NOT_KNOWN

    def rest_of(self, name: str) -> List[List[Part]]:
        """Lo que recibe en cada llamada el nombre que se queda con todo lo que sigue: def run(*a), y function run(...a) {}"""
        if name not in self.rests:
            self.rests[name] = []
            for at in self.places.get(name, ()):
                group = self.inside[at] if self.words[at - 1] in ("*", "...") else -1
                function = self.function_of(group) if group >= 0 and self.words[group] == "(" else None
                if function:
                    index = next((number for number, one in enumerate(self.parts(group)) if one[0] == at - 1), 0)
                    self.rests[name] = [call[index:] for call in self.calls_of(function) or () if len(call) > index]
                    break
        return self.rests[name]

    def calls_of(self, function: Function) -> Optional[List[List[Part]]]:
        """Lo que recibe una función en cada llamada de este archivo. NOT_KNOWN si alguna no se ve, o si la recibe otra función:
        quién sabe con qué la llama."""
        if function.start not in self.calls:
            self.calls[function.start] = NOT_KNOWN
            self.calls[function.start] = self._look_for_calls(function)
        return self.calls[function.start]

    def _look_for_calls(self, function: Function) -> Optional[List[List[Part]]]:
        calls: List[List[Part]] = []
        is_method = not self.is_js and self.words[function.start] == "def" and self.words[function.start + 3] in ("self", "cls")
        for name in {self.words[one] for one in function.names}:
            if name in self.written or name == "constructor":  # a["go"](b), y getattr(a, "go")
                return NOT_KNOWN
            for at in self.places.get(name, ()):
                self.spend(5)
                call = at + 1 + (self.words[at + 1] == "?.")
                if at in function.names or self._is_written(at):
                    continue
                if self.words[call] != "(" or self.kinds[call] != MARK:
                    return NOT_KNOWN
                parts, who = self.parts(call), self.words[at - 2]
                if self.words[at - 1] == "." and self.kinds[at - 2] == NAME and self.words[at - 3] != "." and (
                        self.module(who).partition(".")[0] in ("child_process", "fs", "os", "subprocess")):
                    continue  # otra que se llama igual
                is_member = not self.is_js and self.words[at - 1] == "."
                if is_method and is_member:
                    calls.append([(at - 2, at - 1), *parts])  # a.b(c): lo primero que recibe es «a»
                if not is_method or not is_member or who not in ("self", "cls", ")"):  # y con A.b(a, c), lo que se escribe
                    calls.append(parts)
                if is_member and not is_method and parts and who not in ("self", "cls"):
                    calls.append([(at - 2, at - 1), *parts])
        is_member = self.is_js and any(self.words[at - 1] not in ("function", *DECLARES) for at in function.names)
        return NOT_KNOWN if is_member and self.has_computed else calls

    def _is_written(self, at: int) -> bool:
        """Si ahí se escribe una función que se llama igual, o es el nombre de otra cosa."""
        words = self.words
        if not self.is_js:
            return words[at - 1] in ("def", "global", "nonlocal")
        if words[at + 1] == "(":
            return words[at - 1] == "function" or words[at - 2:at] == ["function", "*"] or (
                words[at - 1] not in (".", "?.") and bool(self.function_of(at + 1)))
        if words[at + 1] == ":" and words[at - 1] in ("{", ","):
            return True
        return words[at + 1] == "=" or words[at - 1] in DECLARES

    # --- En Python ---

    def _statement(self, at: int) -> int:
        """Dónde empieza la instrucción en la que está."""
        group, at = self.inside[at], self.mates[at] if 0 <= self.mates[at] < at else at
        while at > 0:
            self.spend(1)
            before = at - 1
            if self.inside[before] != group and not 0 <= self.mates[before] < before or self.kinds[before] == LINE or (
                    self.words[before] == ";" or self.words[before] == ":" and group < 0):
                return at
            at = self.mates[before] if 0 <= self.mates[before] < before else before
        return at

    def _use_py(self, at: int) -> Optional[List[Given]]:
        """Lo mismo, en Python."""
        words, group = self.words, self.inside[at]
        before, after = words[at - 1], words[at + 1]
        if "case" in self.places and self._is_in_case(at):
            return NOT_KNOWN
        if before == "def":
            return NOT_KNOWN if self._is_wrapped(at) else [Given("function", at - 1, self.after(at + 1) - 1)]
        if before == "class":
            return NOT_KNOWN
        if after == ":=":
            return [self._value("=", at + 2)]
        if group >= 0 and words[group] == "(":
            is_first = before in ("(", ",", "*", "**")
            if words[group - 2] == "def":
                if not is_first:
                    return []  # el tipo, o lo que vale si no se lo dan
                told = NOT_KNOWN if self._is_wrapped(group - 1) else self._told(group, at, True)
                stop = next((one for one in self.level(at + 1, self.mates[group]) if words[one] in (",", "=")), at)
                if told is NOT_KNOWN:
                    return NOT_KNOWN
                return [*told, *([self._value("=", stop + 1)] if words[stop] == "=" else [])]
            if is_first and after == "=" and self.is_value(group - 1):
                return []  # a(b=c): es el nombre que tiene en esa función
        start = self._lambda(at)
        if start >= 0:
            return self._told_lambda(start, at)
        top, is_part = at, before in ("*", ",") or after == ","
        while self.inside[top] >= 0 and words[self.inside[top]] in ("(", "[") and not self.is_value(self.inside[top] - 1) and (
                words[top - 1] in (",", "*", "(", "[") and words[
                    self.chain(self.after(top))[0] if top == at else self.after(top)] in (",", ")", "]")):
            top, is_part = self.inside[top], True
        found = self._assigned_py(at, top, is_part)
        if found is NOT_KNOWN or found:
            return found
        if after in CHANGES:
            return [Given("more", at + 2, self.end_of(at + 2))]
        end, last = self.chain(at + 1)
        return (self._grows(at, end, last) if end > at + 1 else None) or []

    def _is_in_case(self, at: int) -> bool:
        """Si está en lo que sigue a «case», donde un nombre recibe lo que se mira: case {"a": b}."""
        while self.inside[at] >= 0:
            at = self.inside[at]
        start = self._statement(at)
        return self.words[start] == "case" and start < at and self.words[start + 1] not in ("=", ".", ",", ")")

    def _assigned_py(self, at: int, top: int, is_part: bool) -> Optional[List[Given]]:
        """a = b, a, c = b, for a in b, with b as a, y case a."""
        words, start = self.words, self._statement(top)
        first = top
        while first > start:
            last, mate = first - 1, self.mates[first - 1]
            is_group = 0 <= mate < last and self.kinds[last] == MARK and not self.is_value(mate - 1)
            if words[last] not in (",", "*") and not is_group and (self.kinds[last] != NAME or words[last] in self.reserved):
                break
            first = mate if 0 <= mate < last else last
        if words[first - 1] == "for" and first > start:
            stop = next((one for one in self.level(top, len(words) - 1) if words[one] == "in" or self.kinds[one] == LINE), top)
            return [Given("part", stop + 1, self._end_of_each(stop + 1))]
        if words[start] == "case" and self.kinds[start + 1] != MARK or words[start] in ("except", "class"):
            return NOT_KNOWN if words[top - 1] == "as" or words[start] == "case" else []
        if words[top - 1] == "as":
            before = [one for one in self.level(start, top) if words[one] in (",", "with")]
            return [Given("part", before[-1] + 1, top - 1)] if words[start] in ("with", "async") and before else NOT_KNOWN
        if words[start] in ("global", "nonlocal", "del", "import", "from"):
            return []
        end, _ = self.chain(self.after(top)) if top == at else (self.after(top), "")
        last = -1
        for one in self.level(self.after(top), len(words) - 1):
            if self.kinds[one] == LINE or words[one] in (";", "lambda"):
                break
            last = one if words[one] == "=" else last
        if last < 0 or self.inside[top] >= 0 or words[start] in ("assert", "return", "if", "while", "print"):
            return []
        is_target = end == last or words[end] in ("=", ",") or words[end] == ":" and top == at
        if not is_target:
            return [] if end == self.after(top) else NOT_KNOWN
        if is_part or end > self.after(top):  # os.environ["a"] = b
            member = words[at + 2] if top == at and words[at + 1] == "." else ""
            return [Given("part", last + 1, self.end_of(last + 1), member)]
        return [self._value("=", last + 1)]

    def _end_of_each(self, start: int) -> int:
        """Dónde termina «b» en for a in b, también en [a for a in b if c]."""
        is_inside = self.inside[start] >= 0
        ends = (":", "for", "if", "async", ",") if is_inside else (":",)
        return next((one for one in self.level(start, len(self.words) - 1) if self.kinds[one] == LINE or (
            self.words[one] in ends or 0 <= self.mates[one] < one)), start)

    def _is_wrapped(self, at: int) -> bool:
        """Si a esa función la recibe otra, que se escribe arriba: @app.route("/")."""
        start = self._statement(at)
        while start > 1 and self.kinds[start - 1] == LINE:
            start = self._statement(start - 2)
            if self.words[start] != "@":
                return False
            last = [self.words[one] for one in self.level(start + 1, self.end_of(start + 1)) if self.kinds[one] == NAME]
            if not last or last[-1] not in KEEPS or self.defined(last[-1]):
                return True
        return False

    def _lambda(self, at: int) -> int:
        """Dónde empieza la función de lambda a, b=c: …, si ese nombre es uno de los que recibe. -1 si no."""
        if self.words[at - 1] not in ("lambda", ",", "*", "**"):
            return -1
        place = at
        while place > 0 and self.words[place] != "lambda":
            self.spend(1)
            if self.kinds[place] == LINE or self.words[place] in (":", ";") or place == self.inside[at]:
                return -1
            place = self.mates[place - 1] if 0 <= self.mates[place - 1] < place - 1 else place - 1
        return place if self.words[place] == "lambda" else -1

    def _told_lambda(self, start: int, at: int) -> Optional[List[Given]]:
        level = self.level(start, len(self.words))
        end = next((one for one in level if self.words[one] == ":" or self.kinds[one] == LINE), start)
        parts, begin = [], start + 1
        for one in [*(one for one in self.level(start + 1, end) if self.words[one] == ","), end]:
            parts.append((begin, one))
            begin = one + 1
        index = next((number for number, one in enumerate(parts) if one[0] <= at < one[1]), -1)
        owner = self._owner(start)
        calls = self.calls_of(Function(start, owner)) if owner and index >= 0 else NOT_KNOWN
        if not calls or self.words[at - 1] in ("*", "**"):
            return NOT_KNOWN
        given = [self._value("=", at + 2)] if self.words[at + 1] == "=" else []
        for call in calls:
            if any(self.words[one] in ("*", "**") or self.words[one + 1] == "=" for one, _ in call):
                return NOT_KNOWN
            given += (Given("told", *one) for one in call[index:index + 1])
        return given


def _named(found: "Optional[re.Match[str]]", member: str) -> str:
    """Cómo se llama algo de Node. Vacío si no es de ahí."""
    name = found[1] + (".promises" if found[2] == "promises" else "") if found else ""
    return name and (f"{name}.{member}" if member else name)
