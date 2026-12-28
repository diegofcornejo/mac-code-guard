"""Qué se sabe de los dominios que nombra un repositorio o un paquete: si son de malware conocido o un servicio de paso, si
están en una lista pública de sitios peligrosos, y desde cuándo existen.

Con las listas se comparan aquí, sin contarle a nadie. La fecha se le pregunta al registro de cada terminación, que recibe solo
el dominio principal. Al dominio nunca se lo contacta, ni para saber su dirección.

Que algo no se pudo comprobar se dice siempre: no es lo mismo que no haber encontrado nada.
"""
import contextlib
import io
import itertools
import json
import os
import queue
import re
import sys
import threading
import time
from collections import Counter
from datetime import date
from typing import (
    Callable, Collection, Dict, FrozenSet, Iterable, Iterator, List, NamedTuple, Optional, Sequence, Set, Tuple)
from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.realpath(__file__))
LIB = os.path.join(os.path.dirname(HERE), "lib")
sys.path[:0] = [HERE, LIB]

from domains import is_shared, kind_of, known_names, rdap_server, registrable  # noqa: E402
from download import NotFound, TooBig, download, next_of  # noqa: E402
from store import FileTooLarge, Store, StoreError  # noqa: E402

INDICATORS = os.path.join(LIB, "indicators.zsh")
OURS = re.compile(r"^export C2_DOMAINS='([^']*)'", re.M)

NEW_DAYS = 180  # en el código del proyecto. Con un año, avisaba de 8 de 42 proyectos populares
YEAR = 365  # en un paquete, donde casi ninguno normal usa un dominio de este año

MAX_ASKED = 200  # dominios a los que se les pregunta la fecha
AT_ONCE = 2  # preguntas a la vez a cada servidor
MAX_OPEN = 50  # y a todos juntos. En la Terminal, un programa puede tener 256 archivos abiertos: así hubo 85 como mucho
WAIT = 5  # segundos para cada una. La más lenta de las 641 que se midieron tardó 2.9
MAX_ANSWER = 64 * 1024  # bytes. La más grande ocupaba 16 KB
MAX_SHOWN = 10  # dominios que se nombran en una frase

# HaGeZi, Threat Intelligence Feeds. Es GPL-3: se baja en cada Mac, y no se copia en este repositorio
LIST = "https://raw.githubusercontent.com/hagezi/dns-blocklists/main/wildcard/tif-onlydomains.txt"
MAX_LIST = 40_000_000  # bytes. El 2026-12-25 ocupaba 15.4 MB, con 860.720 nombres
LIST_NEEDS = 5  # segundos. Con menos no se intenta: bajarla tardó 2, 4.9 y 13.5
MAX_LABELS = 16  # partes de un nombre que se comparan con ella. El más largo de los suyos tenía 15
KEPT_DAYS = 7  # lo que sirve la guardada si no llega otra
RETRY = 3600  # segundos hasta volver a intentarlo. Con una conexión lenta, cada `npm install` esperaría otra vez
SAVED, TRIED = "public-list.txt", "public-list-tried"
HEAD, FIRST = b"# %s %09d\n", re.compile(rb"# (\d{4}-\d\d-\d\d) (\d{9})\n")  # el día en que se bajó, y cuántos nombres tiene
END = b"# fin\n"  # si falta, la guardada está a medias
LINE = re.compile(rb"(?:[a-z0-9_-]+\.)+[a-z0-9-]+\n")
MAX_LINE = 254  # bytes. En el DNS caben 253 letras, y el salto de línea

NO_LIST = "La lista pública de dominios peligrosos no se pudo leer: ningún dominio se comparó con ella."
NO_DATE = "No se pudo saber cuándo se {} {}."

Get = Callable[[str, float, int], bytes]  # una dirección, cuántos segundos se espera y cuántos bytes se aceptan
Answer = Optional[bytes]  # None si el servidor dice que no existe, y vacía si no se pudo saber


class Seen(NamedTuple):
    name: str
    where: str  # el archivo o el paquete
    line: int
    counts: bool  # lo que dice `Place`
    in_package: bool


class DateBudget:
    """Uno por análisis, para llamadas sucesivas (lectura y luego conexiones)."""

    def __init__(self, install: bool = False):
        self.reserve = 20 if install else 0
        self.asked: Set[str] = set()
        self.ages: Dict[Optional[str], Optional[int]] = {}

    def take(self, domains: Iterable[str], connections: bool) -> Dict[str, str]:
        room = MAX_ASKED - len(self.asked) - (0 if connections else self.reserve)
        if room <= 0:
            return {}
        possible = _date_urls(domain for domain in domains if domain not in self.asked)
        urls = dict(itertools.islice(possible.items(), room))
        self.asked.update(urls)  # cuentan también las que no contestan
        return urls


class Note(NamedTuple):
    code: str
    name: str
    where: str
    line: int
    days: Optional[int]  # desde que se registró, si el código habla de eso


class _Question(NamedTuple):
    url: str
    seconds: float
    limit: int


class _Found(NamedTuple):
    """Lo que se supo de todos los nombres. Los de malware conocido están solo en `kinds`."""
    kinds: Dict[str, Optional[str]]
    listed: Optional[Set[str]]  # los que tiene la lista pública. None si no se pudo leer
    domains: Dict[str, Optional[str]]  # el dominio principal de cada nombre
    ages: Dict[Optional[str], Optional[int]]  # falta el dominio del que no se sabe


def ask_server(url: str, seconds: float, limit: int) -> bytes:
    """El `get` de verdad. Una redirección a otro servidor es un error: a ese nadie lo eligió."""
    return bytes(download(url, None, seconds, limit, "application/rdap+json, */*;q=0.5", same_server=True))


def own_names() -> FrozenSet[str]:
    """Los dominios de indicators.zsh. En la Terminal no están sus variables, así que se lee el archivo. Que no haya ninguno es
    un error: sin ellos, todo parecería limpio."""
    with open(INDICATORS, encoding="utf-8") as file:
        found = OURS.search(file.read())
    if not found or not found[1].split():
        raise ValueError("indicators.zsh no trae dominios")
    return frozenset(found[1].split())


# ---------- la lista pública ----------
class _PublicList:
    """La que está guardada en la carpeta de datos, donde puede escribir cualquier programa de la persona."""

    def __init__(self, folder: Optional[Store], today: date) -> None:
        self.folder, self.today = folder, today
        self.age: Optional[int] = None  # en días. None si no hay una que sirva
        self.names = 0
        with contextlib.suppress(StoreError, OSError, ValueError):
            found = folder and FIRST.fullmatch(next(folder.lines(SAVED, MAX_LIST + 100), b""))
            if found:
                age = (today - date.fromisoformat(found[1].decode())).days
                if -1 <= age <= KEPT_DAYS:  # la de mañana es de hoy: la persona viajó hacia el oeste
                    self.age, self.names = age, int(found[2])

    def is_due(self) -> bool:
        """Si toca bajarla. Se anota antes de intentarlo, así cuenta también lo que se corta. Si no se puede anotar no se baja:
        tampoco se podría guardar, y serían 15 MB en cada instalación."""
        if not self.folder or self.age is not None and self.age <= 0:
            return False
        with contextlib.suppress(StoreError, OSError):
            tried, now = "", int(time.time())
            with contextlib.suppress(FileTooLarge):  # no la escribió este programa: no es un intento
                tried = self.folder.read(TRIED, 100) or ""
            if not (tried.isdecimal() and 0 <= now - int(tried) < RETRY):
                self.folder.write(TRIED, str(now))
                return True
        return False

    def keep(self, raw: bytes) -> None:
        """Guarda los nombres de la que llegó, si está entera y no perdió más de la mitad. Una muy vieja ya no sirve para
        comparar. De uno más largo quedan las partes que mira `find`: rechazar la lista por él sería dejar que cualquiera la
        apague para todos."""
        names = odd = 0
        lines, kept, day = io.BytesIO(raw), io.BytesIO(), str(self.today).encode()
        kept.write(HEAD % (day, 0))
        is_rest = False  # si es lo que sigue de una línea en la que no cabe un nombre
        for line in iter(lambda: lines.readline(MAX_LINE), b""):
            if LINE.fullmatch(line) and not is_rest:
                names += 1
                kept.write(b".".join(line.rsplit(b".", MAX_LABELS)[-MAX_LABELS:]))
            elif line.strip() and not (is_rest or line.startswith(b"#")):
                odd += 1
            is_rest = not line.endswith(b"\n")
        if names and raw.endswith(b"\n") and odd * 100 <= names and names * 2 >= self.names:
            kept.write(END)
            kept.seek(0)
            kept.write(HEAD % (day, names))  # ocupa lo mismo que el de arriba
            with contextlib.suppress(StoreError, OSError):
                self.folder.write(SAVED, kept.getvalue())
                self.age = 0

    def find(self, names: Collection[str]) -> Optional[Set[str]]:
        """Cuáles de esos nombres están en ella, o debajo de uno que está. None si no se puede saber.

        De cada línea que se busca queda un número y no el texto: con nombres hechos para eso, los textos ocupan casi cuatro
        veces más. Python cambia esos números cada vez que arranca, así que nadie puede preparar dos líneas con el mismo.
        """
        if self.age is None:
            return None
        wanted = {hash(line) for name in names for line in _lines_over(name)}
        wanted.add(hash(END))
        with contextlib.suppress(StoreError, OSError):
            found = wanted.intersection(map(hash, self.folder.lines(SAVED, MAX_LIST + 100)))  # línea por línea
            if hash(END) in found:
                return {name for name in names if not found.isdisjoint(map(hash, _lines_over(name)))}
            self.folder.remove(SAVED)  # para que se baje otra
        return None


def _lines_over(name: str) -> List[bytes]:
    """Las líneas de la lista que cubren un nombre: para «a.b.com», la suya y la de «b.com», pero no la de «com»."""
    labels = name.split(".")[-MAX_LABELS:]
    return [(".".join(labels[start:]) + "\n").encode() for start in range(len(labels) - 1)]


# ---------- las preguntas ----------
def _ask(questions: Sequence[_Question], get: Get, until: float) -> Dict[str, Answer]:
    """Lo que contestó cada dirección. Falta la que no contestó antes de `until`. Van en orden, pero sin esperar a un servidor
    que ya tiene las suyas: uno lento no detiene a los demás."""
    waiting = [(urlsplit(question.url).netloc, question) for question in questions]
    busy: "Counter[str]" = Counter()  # cuántas tiene ahora cada servidor
    lock = threading.Lock()
    done: "queue.SimpleQueue[Tuple[str, Answer]]" = queue.SimpleQueue()

    def take() -> Optional[Tuple[str, _Question]]:
        with lock:
            for place, (server, _) in enumerate(waiting):
                if busy[server] < AT_ONCE:
                    busy[server] += 1
                    return waiting.pop(place)
        return None

    def run() -> None:
        while time.monotonic() < until:
            taken = take()
            if not taken:  # las que quedan son de servidores ocupados: las toma quien está con ellos, cuando termine
                return
            server, (url, seconds, limit) = taken
            answer: Answer
            try:
                answer = get(url, min(seconds, until - time.monotonic()), limit)
                if len(answer) > limit:
                    raise TooBig()
            except NotFound:
                answer = None
            except Exception:  # noqa: BLE001  (el error no se guarda: tiene adentro la conexión, que quedaría abierta)
                answer = b""
            with lock:
                busy[server] -= 1
            done.put((url, answer))

    for _ in range(min(MAX_OPEN, len(questions))):
        threading.Thread(target=run, daemon=True).start()
    answers: Dict[str, Answer] = {}
    with contextlib.suppress(TimeoutError):
        while len(answers) < len(questions):
            url, answer = next_of(done, until - time.monotonic())
            answers[url] = answer
    return answers


def _date_urls(domains: Iterable[str]) -> Dict[str, str]:
    """Dónde se pregunta la fecha de cada dominio, hasta MAX_ASKED. Faltan los de un registro que no la da."""
    servers = ((domain, rdap_server(domain)) for domain in domains)
    return dict(itertools.islice(((domain, f"{server}domain/{domain}") for domain, server in servers if server), MAX_ASKED))


def _age(answer: Answer, today: date) -> Optional[int]:
    """Hace cuántos días se registró un dominio. None si nadie lo tiene, y ValueError si no se sabe."""
    if answer is None:
        return None
    try:
        events = json.loads(answer)["events"]
        dates = [date.fromisoformat(one["eventDate"][:10]) for one in events if one.get("eventAction") == "registration"]
        days = (today - max(dates)).days
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError) as error:
        raise ValueError("sin fecha") from error
    if days < -1:  # la fecha es de Londres: en América, de noche, la de un dominio de hoy es la de mañana
        raise ValueError("fecha futura")
    return max(days, 0)


def _ages(urls: Dict[str, str], answers: Dict[str, Answer], today: date) -> Dict[Optional[str], Optional[int]]:
    """La edad de cada dominio, como la da `_age`. Faltan aquellos de los que no se sabe."""
    ages: Dict[Optional[str], Optional[int]] = {}
    for domain, url in urls.items():
        with contextlib.suppress(ValueError):
            ages[domain] = _age(answers.get(url, b""), today)
    return ages


def _code_of(days: Optional[int], in_package: bool) -> Optional[str]:
    if days is None:
        return "domain_unregistered"
    if days < (YEAR if in_package else NEW_DAYS):
        return "domain_new"
    return "domain_young" if days < YEAR else None


# ---------- todo junto ----------
def _unknown(names: Sequence[str]) -> str:
    shown = [name.replace(".", "[.]") for name in names[:MAX_SHOWN]]
    last = f"{len(names) - MAX_SHOWN} más" if len(names) > MAX_SHOWN else shown.pop()
    return NO_DATE.format("registraron" if shown else "registró", f"{', '.join(shown)} y {last}" if shown else last)


def _to_compare(seen: Sequence[Seen], kinds: Dict[str, Optional[str]]) -> List[str]:
    """Los nombres que se buscan en la lista pública y por su fecha: los que cuentan, si no son ya de malware conocido. Primero
    los del proyecto, por si no alcanza para todos."""
    by_place = sorted(seen, key=lambda one: one.in_package)
    return list(dict.fromkeys(one.name for one in by_place if one.counts and kinds[one.name] != "known"))


def _codes(one: Seen, found: _Found) -> Iterator[Tuple[str, Optional[int]]]:
    """Lo que se dice de un nombre en un lugar, y sus días si es por la fecha."""
    if found.kinds[one.name]:
        yield f"domain_{found.kinds[one.name]}", None
    if not one.counts:
        return
    if found.listed and one.name in found.listed:
        yield "domain_listed", None
    domain = found.domains.get(one.name)
    if domain in found.ages:
        code = _code_of(found.ages[domain], one.in_package)
        if code:
            yield code, found.ages[domain]


def _unchecked(found: _Found) -> List[str]:
    undated = [domain for domain in dict.fromkeys(found.domains.values()) if domain and domain not in found.ages]
    return ([NO_LIST] if found.listed is None else []) + ([_unknown(undated)] if undated else [])


def check(
    seen: Sequence[Seen], today: date, get: Get, folder: Optional[Store], seconds: float = 60,
    *, candidates: Optional[Sequence[Seen]] = None, budget: Optional[DateBudget] = None, connections: bool = False,
) -> Tuple[List[Note], List[str]]:
    """Lo que se sabe de cada dominio, en el orden de `seen`, y lo que quedó sin comprobar, en frases para la persona.

    Los conocidos y los de paso se buscan entre todos. La lista pública y la fecha son solo para los que cuentan y no son
    conocidos. `seconds` es para todas las preguntas juntas. Sin `folder`, la lista pública queda sin comprobar.

    Conviene llamarla una vez con todo: si baja la lista, otra que empiece mientras tanto no la espera.
    """
    until = time.monotonic() + seconds
    if connections:
        seen = [one._replace(in_package=True) for one in seen]  # también se usa el umbral de un año
    known = known_names() | own_names()
    kinds = {name: kind_of(name, known) for name in {one.name for one in seen}}
    names = _to_compare(seen, kinds)
    # La selección de fecha nunca restringe las tres listas. No se aceptan nombres
    # fuera de la lectura. El orden de candidates da prioridad a las directas.
    selected = names
    if candidates is not None and not connections:
        places = set(seen)
        selected = _to_compare([one for one in seen if not one.in_package] +
                               [one for one in candidates if one in places], kinds)
    domains = {name: registrable(name) for name in selected if not is_shared(name)}
    budget = budget or DateBudget()
    urls = budget.take(dict.fromkeys(filter(None, domains.values())), connections)

    questions = [_Question(url, WAIT, MAX_ANSWER) for url in urls.values()]
    public = _PublicList(folder, today)
    if names and seconds >= LIST_NEEDS and public.is_due():
        questions.insert(0, _Question(LIST, seconds, MAX_LIST))  # si algo no alcanza, que no sea ella
    answers = _ask(questions, get, until)
    public.keep(answers.pop(LIST, None) or b"")
    listed = public.find(names) if names else set()
    budget.ages.update(_ages(urls, answers, today))
    found = _Found(kinds, listed, domains, budget.ages)
    notes = [Note(code, one.name, one.where, one.line, days) for one in seen for code, days in _codes(one, found)]
    return notes, _unchecked(found)
