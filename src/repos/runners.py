"""Las funciones que corren una orden: dónde se las llama, aunque el archivo les ponga otro nombre, y dónde se le dan a alguien
que las puede llamar."""
import os
import re
import sys
from typing import List, NamedTuple, Set, Tuple

sys.path[:0] = [os.path.dirname(os.path.realpath(__file__))]

from given import DECLARES, EQUALS, Names  # noqa: E402
from pieces import NAME, TEXT  # noqa: E402

RUNNER = re.compile(
    r"child_process\.(?:exec|spawn)\w*|subprocess\.(?:run|call|Popen|check_call|check_output|getoutput|getstatusoutput)"
    r"|os\.(?:system|popen|startfile|exec[lv]\w{0,3}|spawn[lv]\w{0,3}|posix_spawnp?)|pty\.spawn"
    r"|asyncio\.(?:subprocess\.)?create_subprocess_\w+|builtins\.(?:exec|eval)")
OWNERS = {"child_process", "subprocess", "pty", "asyncio.subprocess", "builtins"}
MAY_OWN = OWNERS | {"os", "asyncio"}  # de estos se usan muchas otras cosas
SHORT = 20_000  # letras donde un nombre de una o dos letras es el mismo
MAX_NAMES = 500


class Runners(NamedTuple):
    calls: List[Tuple[int, int]]  # dónde se llama a cada una, y dónde empieza lo que recibe
    handed: List[int]  # dónde se le da a alguien


def runners_in(names: Names) -> Runners:
    return _Search(names).found


class _Search:
    def __init__(self, names: Names) -> None:
        self.names, self.found = names, Runners([], [])
        self.named: List[Tuple[int, str]] = []  # dónde está cada nombre que tiene una, y cuál
        words = names.words
        for word in ("require", "import") if names.is_js else ("import_module", "__import__"):
            for at in names.places.get(word, ()):
                what = words[at + 2].strip("\"'`").replace("node:", "") if words[at + 1] == "(" else ""
                if what in MAY_OWN:
                    self._follow(at, names.after(at + 1), what)
        for at, one in names.imported.items():
            if one.name in MAY_OWN or RUNNER.fullmatch(one.name):
                self.named.append((at, one.name))
        seen: Set[Tuple[str, str]] = set()
        for at, what in self.named:  # crece mientras se recorre
            if len(seen) == MAX_NAMES:  # los demás no se miran
                self.found.handed.append(names.pieces.starts[at])
                break
            if (words[at], what) not in seen:
                seen.add((words[at], what))
                self._look_for(at, what)

    def _look_for(self, origin: int, what: str) -> None:
        names, words = self.names, self.names.words
        names.spend(len(names.places.get(words[origin], ())))
        is_assigned = words[origin + 1] == "=" and bool(RUNNER.fullmatch(what))  # class A: run = subprocess.run
        for at in names.places.get(words[origin], ()):
            if is_assigned and words[at - 1] == "." and words[at + 1] == "(":
                self._follow(at, at + 1, what)
            is_far = len(words[origin]) < 3 and abs(names.pieces.starts[at] - names.pieces.starts[origin]) > SHORT
            if at != origin and at not in names.imported and not is_far and words[at - 1] not in (".", "?.") and not (
                    names.is_js and names.is_key(at) or words[at + 1] == "=" and names.kinds[at + 2] != NAME):
                self._follow(at, at + 1, what)

    def _follow(self, start: int, end: int, what: str) -> None:
        """Qué se hace con eso, que está entre esos lugares."""
        names, words = self.names, self.names.words
        while what in MAY_OWN and (words[end] in (".", "?.") or words[end] == "[" and names.kinds[end + 1] == TEXT):
            member = words[end + 1].strip("\"'`")
            end = names.after(end) if words[end] == "[" else end + 2
            what = f"{what}.{member}"
        is_runner = bool(RUNNER.fullmatch(what))
        if not is_runner and what not in OWNERS:
            return
        while words[start - 1] == "await" or words[start - 1] == "(" and names.mates[start - 1] == end:  # promisify(exec)
            is_group = words[start - 1] == "("
            called = names.start_of(start - 1) if is_group else start - 1
            if is_group and called < start - 1 and words[start - 2] != "promisify":
                break
            start, end = called, end + is_group
        if words[end] == "." and words[end + 1] in ("call", "apply", "bind"):
            self.found.handed.append(names.pieces.starts[start])
        elif words[end] == "(" and is_runner:
            self.found.calls.append((names.pieces.starts[start], names.pieces.ends[end]))
        elif words[end] not in (".", "?.", "(") and not self._is_named(start, end, what) and not self._is_seen(start, end):
            self.found.handed.append(names.pieces.starts[start])

    def _is_named(self, start: int, end: int, what: str) -> bool:
        """Si se le pone otro nombre: a = b, y { c: a } = b."""
        names, words = self.names, self.names.words
        group = names.inside[start]
        is_given = group >= 0 and words[group] == "(" and not names.is_js and words[group - 2] != "def"  # go(a=b)
        if words[start - 1] != "=" or is_given or words[end] in ("||", "&&", "?", "or", "and", "if"):
            return False
        if words[start - 2] == "}":
            return all([self._is_unpacked(*one, what) for one in names.parts(names.mates[start - 2])])
        self.named += [(start - 2, what)] if names.kinds[start - 2] == NAME else []
        return names.kinds[start - 2] == NAME and words[start - 3] not in (".", "?.")

    def _is_unpacked(self, start: int, end: int, what: str) -> bool:
        """{ a }, { a: b }, { "a": b }, { ["a"]: b } y { ...b }"""
        names, words = self.names, self.names.words
        if words[start] == "...":
            place, member = start + 1, ""
        else:
            colon = next((one for one in names.level(start, end) if words[one] == ":"), -1)
            place, member = colon + 1 or start, words[start + (words[start] == "[")].strip("\"'`")
        if names.kinds[place] != NAME:
            return not member.isidentifier()
        self.named.append((place, f"{what}.{member}" if member else what))
        return True

    def _is_seen(self, start: int, end: int) -> bool:
        """Si solo se mira cuál es, o se lo da a otro archivo."""
        names, words, group = self.names, self.names.words, self.names.inside[start]
        if words[start - 1] in ("typeof", "import", "from", "del", *EQUALS, *DECLARES) or words[end] in EQUALS:
            return True
        return group >= 0 and words[group] == "{" and (
            words[group - 1] == "export" or words[group - 1] == "=" and "exports" in words[group - 4:group])
