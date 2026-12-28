"""Las otras funciones que corren un texto como código, o una orden. Casi ningún programa las usa.

Se miran solo en un archivo que descarga algo, y lo que se encuentra así es siempre una duda. La lista está cerrada: las que
faltan se cuentan en la documentación, y no se agregan de a una.
"""
import os
import re
import sys
from bisect import bisect_left
from typing import Dict, Iterator, List, Optional, Tuple

sys.path[:0] = [os.path.dirname(os.path.realpath(__file__))]

from given import GLOBALS, Part  # noqa: E402
from pieces import NAME, TEXT  # noqa: E402
from values import A_TERMINAL, Values  # noqa: E402

MAY_HAVE_ONE = re.compile(  # si vale la pena buscarlas
    r"constructor|\bReflect\b|setTimeout|setInterval|createObjectURL|data:|NODE_OPTIONS|ctypes|pexpect|yaml|runsource|runcode"
    r"|interact|InteractiveConsole|import_module|__import__|\b(?:import|from)[ \t]{1,9}sh\b")
MAX_PLACES = 100  # veces que está uno de una o dos letras: en un archivo comprimido el mismo es de cosas que no tienen que ver
TIMERS = ("setTimeout", "setInterval")
OF_A_LIBRARY = "system popen execv execve execvp execl execlp".split()  # lo que se le pide a la de C, con ctypes
OF_A_CONSOLE = "runsource runcode push interact".split()  # y a la de Python, con code
ADDRESS = re.compile(r"\s*(?:data|blob):", re.I)
RUN_IT = re.compile(r"pexpect\.(?:runu?|spawnu?|popen_spawn\.PopenSpawn)")
OF_SH = re.compile(rf"sh\.(?:.*\.)?(?:Command|sudo|{A_TERMINAL.pattern})", re.S | re.I)  # el paquete sh: sh.bash("-c", a)


def first_other(values: Values) -> Optional[int]:
    """Dónde está la primera que recibe algo que no se sabe."""
    names = values.names
    found = _Others(values)
    for at, parts in found.in_js() if names.is_js else found.in_python():
        if parts is None or not all(map(values.knows, parts)):
            return names.pieces.starts[at]
    return None


def timer(values: Values, gets: List[int]) -> Optional[int]:
    """Dónde recibe setTimeout(a, 1) algo que se descargó en uno de esos lugares, y no una función."""
    names, starts, ends = values.names, values.names.pieces.starts, values.names.pieces.ends
    waiting = [(at, names.words[one]) for at, (one, end) in _Others(values).timed()
               if end == one + 1 and names.kinds[one] == NAME]
    seen = {name for _, name in waiting}
    for place, name in waiting:  # crece mientras se recorre
        if len(name) <= 2 and len(names.places.get(name, ())) > MAX_PLACES:
            return starts[place]
        uses = names.uses(name)
        if not uses.is_all or any(one.how not in ("=", "part") for one in uses.given):
            continue
        for one in uses.given:
            words = names.words[one.start:one.end]
            names.spend(len(words))
            if one.start == one.end or {"=>", "function"} & set(words):
                continue
            if bisect_left(gets, starts[one.start]) < bisect_left(gets, ends[one.end - 1]):
                return starts[place]
            more = {names.words[at] for at in range(one.start, one.end) if names.kinds[at] == NAME and (
                names.words[at - 1] not in (".", "?."))} - seen
            seen |= more
            waiting += [(place, word) for word in sorted(more)]
    return None


class _Others:
    def __init__(self, values: Values) -> None:
        self.values, self.names, self.words = values, values.names, values.names.words
        self.made: Dict[str, bool] = {}  # si lo que recibe cada nombre es la dirección de un texto

    # --- En JavaScript ---

    def in_js(self) -> Iterator[Tuple[int, List[Part]]]:
        """Dónde está cada una, y lo que hay que saber de ella."""
        names, words = self.names, self.words
        makers = {"Function"}
        for at in names.places.get("constructor", ()):  # (async () => {}).constructor hace una función con un texto
            if words[at - 1] == "." and words[at - 2] == ")" and self._has_function(names.mates[at - 2], at - 2):
                start = names.start_of(at + 1)
                if words[at + 1] == "(":
                    yield at, names.parts(at + 1)
                elif words[start - 1] == "=" and names.kinds[start - 2] == NAME:
                    makers.add(words[start - 2])
            elif words[at + 1] == ":" and words[at - 1] in ("{", ","):  # const { constructor: a } = …
                stop = names.mates[names.inside[at]] + 1
                if words[stop] == "=" and self._has_function(stop, names.end_of(stop + 1)):
                    makers.add(words[at + 2])
        for at in (at for one in sorted(makers - {"Function"}) for at in names.places.get(one, ())):
            if words[at + 1] == "(" and words[at - 1] not in (".", "?."):
                yield at, names.parts(at + 1)
        for at in names.places.get("construct", ()):
            parts = names.parts(at + 1) if words[at - 2:at] == ["Reflect", "."] and words[at + 1] == "(" else []
            if parts and words[parts[0][1] - 1] in makers:
                yield at, parts[1:]
        for at, part in self.timed():
            if self.values.written_in(part) is not None:
                yield at, [part]
        for at in names.places.get("import", ()):
            parts = names.parts(at + 1) if words[at + 1] == "(" else []
            if parts and self._is_made_here(*parts[0]):
                yield at, parts[:1]

    def _has_function(self, start: int, end: int) -> bool:
        return self._has("=>", (start, end)) or self._has("function", (start, end))

    def _has(self, word: str, part: Part) -> bool:
        self.names.spend(part[1] - part[0])
        return word in self.words[slice(*part)]

    def timed(self) -> Iterator[Tuple[int, Part]]:
        """Lo primero que recibe cada setTimeout(a, 1)."""
        names, words = self.names, self.words
        for at in (at for one in TIMERS for at in names.places.get(one, ())):
            is_own = words[at - 1] in (".", "?.") and words[at - 2] not in GLOBALS
            parts = names.parts(at + 1) if words[at + 1] == "(" and not is_own else []
            if parts:
                yield at, parts[0]

    def _is_made_here(self, start: int, end: int) -> bool:
        """Si es la dirección de un texto, o un nombre que la recibe: «data:text/javascript,…», y URL.createObjectURL(a)."""
        name = self.words[start] if end - start == 1 and self.names.kinds[start] == NAME else ""
        if name:
            if name not in self.made:
                self.made[name] = False  # mientras se mira
                self.made[name] = any(
                    self._is_made_here(one.start, one.end) for one in self.names.uses(name).given if one.how == "=")
            return self.made[name]
        text = self.values.written_in((start, end))
        return bool(text and ADDRESS.match(text)) or self._has("createObjectURL", (start, end))

    # --- En Python ---

    def in_python(self) -> Iterator[Tuple[int, Optional[List[Part]]]]:
        """Lo mismo, con cada módulo que el archivo importa. None si ya se sabe que no se sabe."""
        names, words = self.names, self.words
        roots = {one.name.partition(".")[0] for one in names.imported.values()}
        owners = {words[at] for at in names.imported}
        if "ctypes" in roots:
            for at in self._calls(OF_A_LIBRARY):
                if words[at - 1] == "." and names.module_in(names.start_of(at + 1), at) != "os":
                    yield at, names.parts(at + 1)
        if "code" in roots:
            for at in self._calls(OF_A_CONSOLE):
                parts = names.parts(at + 1)
                if words[at] != "push" or names.places.get("InteractiveConsole"):
                    yield at, [one for one in parts if words[one[0]] == "readfunc"] if words[at] == "interact" else parts
        if "yaml" in roots:
            for at in self._calls("unsafe_load unsafe_load_all load load_all".split()):
                parts = names.parts(at + 1)
                if words[at][:6] == "unsafe" or any(self._has("UnsafeLoader", one) for one in parts[1:]):
                    yield at, parts[:1]
        for at in (at for one in sorted(owners) for at in names.places[one]) if roots & {"pexpect", "sh"} else ():
            group = names.chain(at + 1)[0]
            called = names.module_in(at, group) if at not in names.imported and words[group] == "(" else ""
            if RUN_IT.fullmatch(called) and not self.values.is_command_told(names.pieces.ends[group]):
                yield at, None
            elif OF_SH.fullmatch(called):
                yield at, names.parts(group)

    def _calls(self, called: List[str]) -> Iterator[int]:
        return (at for one in called for at in self.names.places.get(one, ()) if self.words[at + 1] == "(")


def options_of_node(values: Values) -> Iterator[Tuple[int, Part]]:
    """Dónde se pone NODE_OPTIONS, que Node lee antes de correr cualquier programa, y qué se le da."""
    names, words = values.names, values.names.words
    for at in (*names.places.get("NODE_OPTIONS", ()), *names.quoted.get("NODE_OPTIONS", ())):
        end = at + 1 + (names.kinds[at] == TEXT and words[at + 1] == "]")
        if words[end] in ("=", "+=", "||=", "??=") or words[end] == ":" and names.is_key(at):
            yield at, (end + 1, names.end_of(end + 1))


def imported_in(values: Values) -> Iterator[Tuple[int, str]]:
    """Dónde importa cada módulo un programa de Python, y cómo se llama cada parte de su nombre."""
    names, words = values.names, values.names.words
    for at, one in names.imported.items() if not names.is_js else ():
        yield from ((at, part) for part in one.name.split("."))
    for at in (*names.places.get("import_module", ()), *names.places.get("__import__", ())):
        if words[at + 1] == "(" and names.kinds[at + 2] == TEXT:
            yield from ((at, part) for part in words[at + 2].strip("\"'").split("."))
