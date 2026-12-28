"""Los indicadores de un malware conocido que nombra un archivo, y si los usa.

Un repositorio sobre seguridad también los nombra: en su documentación, en una lista o en una prueba. Por eso solo cuenta como
usado el que está en una dirección, en una orden que lo corre o lo escribe, o en una variable de un programa que se conecta a
algún lado. En lo que corre solo cuentan todos. Llegan en variables de entorno, desde src/lib/indicators.zsh, que es la única
lista.
"""
import os
import re
import sys
from itertools import islice
from typing import Dict, Iterator, Optional

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "lib")]

from commands import GETS  # noqa: E402
from domains import DOCUMENTS, TooMuchWork, is_aside  # noqa: E402
from own_list import indicator  # noqa: E402
from signs import Sign, sign, suffix_of, uses_hash, without_comments  # noqa: E402

BEFORE = 200  # letras de la línea que dicen cómo se usa
MAX_MENTIONS = 2000  # las que se miran de un archivo. Una lista nombra cada uno una vez
ADDRESS = re.compile(r"//[^\s\"'`<>]*\Z")
CONNECTS = re.compile(
    r"(?:\b(?:curl|wget|nc|ncat|netcat|telnet|ssh|scp|sftp|socat|ping|openssl|iwr|irm|Invoke-WebRequest)\s[^\n;|&]*"
    r"|\b(?:host(?:name)?|server|endpoint|proxy|gateway|registry|base_?url|api)[\"'`]?\s{0,9}[:=]\s{0,9}[\"'`]"
    r"|\b(?:connect|createConnection|fetch|request|urlopen|Socket|dial)\s{0,9}\([^\n;]*)\Z", re.I)
RUNS = re.compile(
    r"\b(?:python[\d.]*|node|bash|zsh|sh|open|exec\w*|spawn\w*|Popen|system|run|call|nohup|chmod|curl|wget|writeFile\w*"
    r"|createWriteStream|mkdirs?|installer|launchctl)\b[^\n;|&]*\Z")
CAN_CONNECT = re.compile(  # en alguna parte del archivo
    r"\b(?:curl|wget|nc|ncat|netcat|telnet|ssh|scp|sftp|socat|iwr|irm|Invoke-WebRequest)\s"
    r"|\b(?:connect|createConnection|Socket|WebSocket|dial)\s{0,9}\(")
GIVEN = re.compile(  # C2 = "…", y también const o = { c2: "…" }
    r"(?<![\w$.\]])(?P<name>[\w$.]{1,99})[\"'`]?\s{0,9}(?::\s{0,9}[\w<>\[\]]{1,30}\s{0,9})?(?::?=|(?P<property>:))"
    r"\s{0,9}(?P<list>[\[(])?\s{0,9}[\"'`]?\Z")
WHOLE = re.compile(r"[^\s\"'`,;\])}]*(?::\d{1,5})?[\"'`]?\s{0,9}[\])}]{0,9}\s{0,9}(?:[;,&]|#|//|\Z)")  # y nada más
LISTED = re.compile(r"\s*(?:-\s+)?[\"'`]?[^\s\"'`]*[\"'`]?,?\s*")  # un texto solo en su línea es parte de una lista


class Indicators:
    """Los que hay, en un solo patrón para cada tipo. Sin alguno, KeyError: con una lista vacía todo parecería limpio."""

    def __init__(self) -> None:
        def either(*names: str) -> str:
            return "|".join(re.escape(one) for name in names for one in indicator(name))

        for name in ("EXT_NAMES", "MALWARE_PROCESS"):  # no son listas: un patrón puede tener espacios
            indicator(name)
        files = [one for name in ("FAMILY_HOME_FILES", "FAMILY_SYSTEM_FILES", "FAMILY_PACKAGE") for one in indicator(name)]
        # «.npc» suelto también es una clase de CSS: hace falta la barra que lo hace una ruta
        loose = "|".join(re.escape(one) for one in files if one[0] == "." and "/" not in one)
        clear = "|".join(re.escape(one) for one in files if one[0] != "." or "/" in one)
        self.pattern = re.compile(
            # Un nombre cubre sus subdominios, y no es otro que lo tiene adentro
            rf"(?P<host>(?<![\w-])(?:{either('C2_DOMAINS', 'C2_IPS_STATIC', 'C2_IPS_FAMILY')})(?![\w-]|[.:][\w-]*[a-z]|\.\d))"
            rf"|(?P<file>(?:(?<![\w.-])(?:{clear})|(?<=/)(?:{loose})|(?<![\w./-])(?:{loose})(?=/))(?![\w.-]))"
            rf"|(?P<process>{os.environ['MALWARE_PROCESS']})|(?P<name>{os.environ['EXT_NAMES']})", re.I)

    @staticmethod
    def _name(found: "re.Match[str]") -> str:
        return (found[0].lstrip(" /") if found["process"] else found[0]).lower()

    def signs_in(self, text: str, path: str, runs_alone: bool, commands: Optional[str] = None) -> Iterator[Sign]:
        """Cada indicador una vez: donde se usa, o si no, donde se nombra. `commands` es lo que corre solo, si no es todo el
        archivo. Puede terminar con `TooMuchWork`."""
        if not self.pattern.search(text) and not (commands and self.pattern.search(commands)):
            return
        may_use = runs_alone or not is_aside(path)
        # Un documento que nombra una orden, «markdownlint README.md», no corre
        is_all = runs_alone and commands is None and suffix_of(path) not in DOCUMENTS
        in_commands = self.pattern.finditer(commands or "")
        run = {self._name(found) for found in islice(in_commands, MAX_MENTIONS)}
        code = without_comments(text, uses_hash(text, path)) if may_use and not runs_alone else text
        connects = may_use and bool(CAN_CONNECT.search(code) or GETS.search(code))
        named: Dict[str, int] = {}
        used: Dict[str, int] = {}
        properties: Dict[str, Dict[str, int]] = {}
        mentions = self.pattern.finditer(text)
        for found in islice(mentions, MAX_MENTIONS):
            name = self._name(found)
            if name in used:
                continue
            given = self._given_to(code, found) if connects and found["host"] else None
            if given and given["property"]:
                properties.setdefault(given["name"], {}).setdefault(name, found.start())
            if is_all or name in run or given and not given["property"] or may_use and self._is_used(code, found):
                used[name] = found.start()
            elif not found["process"] or found[0][0] == "/":  # sin la orden que lo corre, solo una ruta dice algo
                named.setdefault(name, found.start())
        for places in properties.values():
            if len(places) == 1:  # [{domain: "…"}, {domain: "…"}] es una lista
                used = {**places, **used}
        for name in sorted(run - used.keys()):  # escrito con «\\u…»
            used[name] = 0
        for name, place in used.items():
            yield sign("indicator", text, place, name)
        for name, place in named.items():
            if name not in used:
                yield sign("indicator_text", text, place, name)
        if next(mentions, None) or next(in_commands, None):
            raise TooMuchWork

    @staticmethod
    def _given_to(code: str, found: "re.Match[str]") -> "Optional[re.Match[str]]":
        """El nombre que lo recibe, si recibe solo eso."""
        place = found.start()
        before = code[max(0, place - BEFORE):place].rpartition("\n")[2]
        after = code[place:found.end() + BEFORE].partition("\n")[0]
        given = GIVEN.search(before) if after.startswith(found[0]) else None
        whole = WHOLE.match(after) if given else None
        return given if whole and not (given["list"] and whole[0][-1:] == ",") else None

    @staticmethod
    def _is_used(code: str, found: "re.Match[str]") -> bool:
        place = found.start()
        if found["name"] or code[place:found.end()] != found[0]:  # estaba en un comentario
            return False
        before = code[max(0, place - BEFORE):place].rpartition("\n")[2]
        if found["host"]:
            after = code[place:found.end() + BEFORE].partition("\n")[0]
            is_listed = len(before) < BEFORE and LISTED.fullmatch(before + after)
            return not is_listed and bool(ADDRESS.search(before) or CONNECTS.search(before))
        return bool(RUNS.search(before))
