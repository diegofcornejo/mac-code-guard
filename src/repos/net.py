"""La red debajo de la lectura de la Terminal: lo que en el texto, sin leerlo por órdenes, parece ejecutar lo que descarga.

Cualquier diferencia entre shell.py y una Terminal de verdad es un lugar donde se puede perder una orden sin decirlo. Por eso se
busca también con unos patrones, que no entienden nada pero tampoco se pierden: algo que descarga y, en la misma línea, algo que
lo ejecuta.

Lo que encuentran es una duda. Solo se descarta lo que está en un comentario, y la orden de la que la lectura ya dijo algo: que
un texto solo se muestre, o que lo lea otro programa, lo dice la lectura, y es a ella a quien se comprueba.
"""
import re
from typing import Callable, Iterable, Iterator, List, Pattern, Tuple

# En «(node|curl|sh)» y en «$(command -v curl)» no se descarga nada
START = r"(?:\b|(?<=\\[nrt]))"  # «\n» también puede ser un salto de línea
DOWNLOAD = re.compile(
    START + r"(?:(?:curl|wget|iwr|irm|Invoke-WebRequest|Invoke-RestMethod)\b(?!\s{0,9}[|)\]])|Net\.WebClient\b)", re.I)
DECODE = re.compile(
    START + r"base64\b[^\n|;&]{0,60}?\s(?:-\w{0,9}d\b|--decode\b)|\bxxd\s{1,9}-\w{0,9}r|\bopenssl\b[^\n|;&]{0,99}?\s-d\b", re.I)
SHELL = r"(?:(?:ba|z|da|k|fi|tc|c)?sh|cmd|powershell|pwsh)(?:\.exe)?|iex|Invoke-Expression"
LANGUAGE = r"python[\d.]{0,5}|node|perl|ruby|php|osascript|bun|deno"
# Lo que puede ir antes del nombre de un programa: sudo -n /usr/bin/
BEFORE = r"(?:(?:sudo|env|exec|nohup|command|xargs|-\w{1,20}|\w{1,50}=[^\s|;&]{0,200})\s{1,9}){0,6}(?:[\w./~$-]{0,99}/)?"
PIPED = re.compile(
    rf"\|&?(?:\s|\\[nrt]){{0,9}}{BEFORE}"
    # Un lenguaje solo ejecuta lo que recibe si no le dan otro programa: «| node -p …» lee datos
    rf"(?:(?:{SHELL})(?![\w./=-])|(?:{LANGUAGE})(?=\s{{0,9}}(?:-(?![\w-])|[\"'`;&|)\n]|\Z)))", re.I)
# Lo que ejecuta el resultado de otra orden: eval "$(…)", bash <(…), sh -c `…`
TAKES = re.compile(
    rf"(?:{START}(?:eval|source|iex|Invoke-Expression)\b|(?<![\w./-])\.(?=\s)"
    rf"|{START}" r"(?:ba|z|da|k)?sh\b(?:\s{1,9}-\w{1,9}){0,3}(?:\s{0,9}<<<)?"
    r"|\bpython[\d.]{0,5}\s{1,9}-c\b|\bnode\s{1,9}-e\b)[\s\"'\\(]{0,20}(?:[$<]?\(|`)", re.I)
LINE_END = re.compile(r"(?<![\\^])\n")  # en Windows, la línea que termina en «^» sigue en la otra
RESULT_END = re.compile(rf"\)|{LINE_END.pattern}")
GAP = r"(?:\s|\\\n)"  # la orden puede seguir en la otra línea
# Una Terminal que le da a otra computadora lo que muestra: nadie hace eso si lo que corre no viene también de ahí
TO_ANOTHER = re.compile(
    rf"(?<![\w.-])(?:ba|z|da|k)?sh(?:{GAP}{{1,9}}--?[\w-]{{1,20}}){{0,5}}"
    rf"(?:{GAP}{{0,9}}\d?[<>]{{1,2}}&?\s{{0,9}}[\w./-]{{1,99}}){{0,4}}"
    rf"{GAP}{{0,9}}\|&?{GAP}{{0,9}}{BEFORE}(?:nc|ncat|netcat|socat|telnet|openssl\s{{1,9}}s_client)\b")
RULES = ((DOWNLOAD, PIPED, LINE_END), (DECODE, PIPED, LINE_END), (TAKES, DOWNLOAD, RESULT_END), (TAKES, DECODE, RESULT_END))
ORDER_END = re.compile(r"\s*(?:[|;&)}\"'`]|\n|\Z)")
MOST = 2100  # letras de una orden que se comparan


def _all_that_follow(first: Pattern, second: Pattern, text: str, stop: Pattern) -> "Iterator[Tuple[re.Match, re.Match]]":
    """Lo primero y lo segundo, cada vez que le sigue sin `stop` en el medio. Cada patrón recorre el texto una vez."""
    befores = first.finditer(text)
    last, waiting, looked = None, next(befores, None), 0
    for found in second.finditer(text) if waiting else ():
        while waiting and waiting.end() <= found.start():
            last, waiting, looked = waiting, next(befores, None), waiting.end()
        if last and stop.search(text, looked, found.start()):
            last = None
        if last:
            looked = found.start()
            yield last, found


def _is_said(orders: Tuple[str, ...], as_run: Callable[[str], str], after: str, before: str) -> bool:
    """Si ya se dijo algo de la orden que empieza en `after`, o de la que termina en `before`. Se compara como está escrita, y
    con lo que tienen sus variables."""
    after, before = after.replace("\\", ""), before.replace("\\", "").rstrip()
    afters, befores = {after, as_run(after)}, {before, as_run(before)}
    return any(one.endswith(orders) for one in befores) or any(one.startswith(orders) and any(
        one.startswith(order) and ORDER_END.match(one, len(order)) for order in orders) for one in afters)


def places_in(text: str, comments: Iterable[Tuple[int, int]], said: Iterable[str],
              as_run: Callable[[str], str]) -> Iterator[int]:
    """Los lugares de un texto donde hay una duda. `said` son las órdenes que descargan de las que ya se dijo algo, y `as_run`
    pone lo que tienen las variables."""
    parts: List[str] = []
    at = 0
    for start, end in sorted(comments):
        parts += (text[at:start], " " * (end - start))
        at = end
    text = "".join((*parts, text[at:]))
    orders = tuple({one[found.start():].replace("\\", "").rstrip() for one in said
                    for found in (DOWNLOAD.search(one), DECODE.search(one)) if found})
    for first, second, stop in RULES:
        for one, other in _all_that_follow(first, second, text, stop):
            start, end = (other if first is TAKES else one).start(), other.start()
            if not orders or not _is_said(orders, as_run, text[start:start + MOST], text[max(start, end - MOST):end]):
                yield one.start()
    yield from (found.start() for found in TO_ANOTHER.finditer(text))
