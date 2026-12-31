"""Evidencias de paquetes. La cobertura del canal no demuestra una respuesta de OSV."""
import contextlib
from collections import Counter
from datetime import date
from typing import Dict, FrozenSet, Iterable, List, NamedTuple, Optional, Protocol, Sequence, Set, Tuple

import domain_checks
from domain_checks import Seen
from domains import NAME, Place, is_shared, kind_of, known_names, registrable
from findings import (
    Finding, MAX_DOMAINS, MAX_QUOTED, RUN_AWAY, package_label, package_labels, report_link, report_number, report_summary)
from guest.packages import (
    Archive, Code, Entry, Inventory, Names, _check, inspect_code, installation_scripts, is_new_place)
from protocol import INCOMPLETE, MAX_MESSAGES, Run, Vulnerability
from reader import Raw

SEVERITY = {"critical": "crítica", "high": "alta", "medium": "media", "low": "baja", "unknown": "desconocida"}
ODD = "La revisión de los paquetes dio resultados que no se entienden, y no están en este informe."
WAIT = "Espera unos días antes de instalarla: si es maliciosa, es más probable que ya la hayan descubierto."


class Check(NamedTuple):
    """Lo que se hace con cada paquete. Lo que falta dice en cuántos no se pudo, y un hallazgo, en cuáles y qué hacer."""
    reason: str
    code: str
    title: str
    action: str


OSV = Check("Paquetes sin una respuesta completa de OSV: {} de {}.", "osv_unanswered",
            "No se sabe qué dice OSV de estos paquetes",
            "Vuelve a analizarlo más tarde. Mientras tanto, no instales las dependencias si no confías en quien lo hizo.")
DATE = Check("Versiones directas sin fecha de publicación comprobada en su registro oficial: {} de {}.", "package_undated",
             "No se sabe cuándo se publicaron estas versiones",
             "Mira la fecha en la página de cada paquete. Si es de hace pocos días, espera antes de instalarlo.")
CODE = Check("Paquetes en los que no se pudieron buscar dominios en todo el código: {} de {}.", "package_unread",
             "Código de paquetes que no se revisó completo",
             "No instales las dependencias si no confías en quien hizo estos paquetes.")


class Advisory(NamedTuple):
    identifier: str
    published: date
    summary: str  # muchos no traen uno, y llega vacío
    malware: bool
    severity: str


class Reply(NamedTuple):
    entry: Entry
    reports: Tuple[Advisory, ...]
    complete: bool


class Publication(NamedTuple):
    entry: Entry
    day: date


class Batch(NamedTuple):
    replies: Tuple[Reply, ...]
    publications: Tuple[Publication, ...]
    code: Tuple[Code, ...]
    complete: bool


class Assessment(NamedTuple):
    found: Tuple[Finding, ...]
    coverage: Tuple[int, int]
    malicious: int
    missing: Tuple[str, ...]
    domains: Tuple[Seen, ...]
    candidates: Tuple[Seen, ...]
    advisories: Tuple[Vulnerability, ...] = ()
    dates: Tuple[int, int] = (0, 0)
    code_scanned: Tuple[int, int] = (0, 0)
    code_omitted: bool = False

    @property
    def raws(self) -> Tuple[Raw, ...]:
        """Para explain junto a los originales del proyecto: no perder el contexto."""
        return tuple(Raw("domain" if one.counts else "domain_aside", one.where, one.line, "", one.name)
                     for one in self.domains)


class Sources(Protocol):
    """Adaptador de confianza de la imagen. Solo por el proxy, respetando Run
    y los límites de transporte antes de materializar. Nunca ejecutar paquetes."""

    def pinned(self, program: str, version: str, run: Run) -> bool: ...

    def osv(self, entries: Tuple[Entry, ...], run: Run) -> Iterable[Reply]:
        """osv-scanner fijado. Acreditar cada consulta y su respuesta íntegra,
        incluso sin hallazgos. No completar por omisión en la salida del programa."""
        ...

    def official_date(self, entry: Entry, run: Run) -> Optional[Publication]:
        """Registro oficial elegido por ecosistema, identidad y versión exactas."""
        ...

    def archive(self, entry: Entry, run: Run) -> Archive:
        """Contenido verificado contra la huella esperada, lectura acotada sin
        enlaces ni extracción en disco. Acreditar también las etapas por archivo.
        Sin archivos cuenta como no revisado: de una carpeta del proyecto, los suyos."""
        ...


def _known() -> FrozenSet[str]:
    """Los de malware que compara `check`. Aquí solo dan prioridad: si falta una lista se sigue, y es `check` quien falla."""
    known: FrozenSet[str] = frozenset()
    for names in (known_names, domain_checks.own_names):
        with contextlib.suppress(OSError, ValueError):
            known |= names()
    return known


def collect(inventory: Inventory, tools: Sources, run: Run, code: bool = True) -> Batch:
    """Invitado. Si una operación falla, no se pierden las respuestas anteriores."""
    entries = tuple(dict.fromkeys(inventory.entries))
    replies, dates, code_rows = [], [], []
    complete = True
    try:
        _check(run)
        if tools.pinned("osv-scanner", "", run) is not True:
            raise ValueError
        _check(run)
        stream = iter(tools.osv(entries, run))
        end = object()
        for _ in range(len(entries) + 1):
            _check(run)
            reply = next(stream, end)
            if reply is end:
                break
            replies.append(reply)
        else:
            complete = False
        _check(run)
    except Exception:
        complete = False
    names = Names(_known(), run)
    for entry in entries:
        try:
            _check(run)
        except TimeoutError:
            complete = False
            break
        try:
            if entry.direct and entry.origin == "registry":
                publication = tools.official_date(entry, run)
                if type(publication) is Publication and publication.entry == entry:
                    dates.append(publication)
        except Exception:
            complete = False
        if code:
            try:
                _check(run)
                code_rows.append(inspect_code(entry, tools.archive(entry, run), names, run))
                _check(run)
            except Exception:
                complete = False
    return Batch(tuple(replies), tuple(dates), tuple(code_rows), complete)


def _rows(rows, kind, expected, twice, missing):
    """Las de los paquetes que se pidieron. Con dos del mismo se miran las dos, y no se sabe cuál vale: van en `twice`."""
    seen = set()
    if type(rows) is not tuple:
        missing.append(ODD)
        return
    for row in rows:
        try:
            if (type(row) is not kind or type(row.entry) is not Entry or type(row.entry.direct) is not bool
                    or row.entry not in expected):
                raise ValueError
        except (ValueError, TypeError):
            missing.append(ODD)
            continue
        if row.entry in seen:
            twice.add(row.entry)
        seen.add(row.entry)
        yield row


def _day(value: object, today: date) -> Optional[date]:
    """None si no es una fecha que ya llegó. Son de Londres: en América, de noche, la de algo de hoy es la de mañana."""
    return min(value, today) if type(value) is date and (value - today).days <= 1 else None


def _reports(rows, today):
    checked, malicious, alerts, matches = set(), set(), [], []
    seen_matches = set()
    groups = {key: [] for key in SEVERITY}
    left = {True: MAX_MESSAGES, False: MAX_MESSAGES}  # aparte: los fallos comunes no dejan afuera uno de malware
    for row in rows:
        if type(row.reports) is not tuple:
            continue
        valid = row.complete is True
        label = package_label(row.entry.name, row.entry.version) if row.reports else ""
        for report in row.reports:
            if type(report) is not Advisory or type(report.identifier) is not str:
                valid = False
                continue
            malware = report.malware is True or report.identifier.startswith("MAL-")
            if malware:
                malicious.add(row.entry)
            if not left[malware]:
                valid = False
                continue
            left[malware] -= 1
            day = _day(report.published, today)
            severity = report.severity if type(report.severity) is str and report.severity in SEVERITY else ""
            # Un número con otra forma o un reporte sin texto también son una respuesta de OSV
            if not (day and severity and type(report.summary) is str and type(report.malware) is bool):
                valid = False
            if malware:
                title = "OSV señala un paquete malicioso"
                level, code, action, into = "alerta", "osv_malware", RUN_AWAY, alerts
            else:
                title = "Gravedad " + SEVERITY.get(severity, "desconocida")
                level, code, action, into = "info", "osv_vulnerability", "", groups[severity or "unknown"]
            place = f"{report_number(report.identifier)} · {day or 'Sin fecha'}"
            one = Finding(level, code, title, "", action, label, place, link=report_link(report.identifier))
            into.append((one, report.summary if type(report.summary) is str else ""))
            key = (row.entry.ecosystem, row.entry.name, row.entry.version, report.identifier)
            if not report.identifier or key not in seen_matches:
                if report.identifier:
                    seen_matches.add(key)
                published = report.published.isoformat() if type(report.published) is date else ""
                matches.append(Vulnerability(
                    row.entry.ecosystem, row.entry.name, row.entry.version, report.identifier,
                    severity or "unknown", published, report.summary if type(report.summary) is str else "",
                    report_link(report.identifier), malware, "OSV"))
        if valid:
            checked.add(row.entry)
    ordered = alerts + [one for group in groups.values() for one in group]
    # Limpiar cuesta, y pueden ser miles: como en explain, solo el texto de los más graves
    found = [one._replace(fragment=report_summary(text)) if number < MAX_QUOTED else one
             for number, (one, text) in enumerate(ordered)]
    return checked, len(malicious), found, matches


def _is_known(name: str, known: FrozenSet[str]) -> Optional[bool]:
    """Si es de malware conocido. None si no es el nombre de un sitio."""
    if not NAME.fullmatch(name) or not (registrable(name) or is_shared(name)):
        return None
    return kind_of(name, known) == "known"


def _domains(rows: Iterable[Code]) -> Tuple[set, List[Seen], List[Seen]]:
    """Los paquetes revisados, los dominios para `check`, y por cuáles se pregunta la fecha. Si los nombres no caben, quedan
    afuera los que menos importan, vengan antes o después: uno conocido nunca espera detrás de otro que no lo es."""
    known = _known()
    kinds: Dict[str, Optional[bool]] = {}
    inspected, given = set(), []
    for code in rows:
        is_whole = code.complete is True and type(code.places) is tuple
        for place in code.places if type(code.places) is tuple else ():
            if type(place) is not Place or type(place.name) is not str or type(place.counts) is not bool:
                is_whole = False
                continue
            if place.name not in kinds:
                kinds[place.name] = _is_known(place.name, known)
            if kinds[place.name] is None:
                is_whole = False
            else:
                given.append((code.entry, place))
        if is_whole:
            inspected.add(code.entry)

    names, places, labels = set(), Counter(), {}
    domains, first, scripts = [], [], []
    for entry, place in sorted(given, key=lambda one: (not kinds[one[1].name], not one[1].counts)):
        if place.name not in names and len(names) >= MAX_DOMAINS:
            inspected.discard(entry)
            continue
        names.add(place.name)
        if not is_new_place(places, entry, place):
            continue
        if entry not in labels:
            labels[entry] = package_label(entry.name, entry.version)
        seen = Seen(place.name, labels[entry], 0, place.counts, True)  # la línea sola no dice de qué archivo es
        domains.append(seen)
        if place.counts and entry.direct:
            first.append(seen)
        elif place.counts and installation_scripts(entry):
            scripts.append(seen)
    return inspected, domains, first + scripts


def assess(inventory: Inventory, replies: Batch, today: date, code: bool = True) -> Assessment:
    """Mac. Una respuesta por identidad completa, no por posición ni por cantidad."""
    entries = tuple(dict.fromkeys(inventory.entries))
    # Una carpeta del propio proyecto no tiene registro. De git y de una dirección ya avisa el lector
    direct = tuple(entry for entry in entries if entry.direct and entry.origin == "registry")
    missing = list(inventory.missing)
    if type(replies) is not Batch:
        replies = Batch((), (), (), False)
    if replies.complete is not True:
        missing.append(INCOMPLETE["packages"])

    def undone(check: Check, expected: Sequence[Entry], done: Set[Entry]) -> None:
        left = [entry for entry in expected if entry not in done]
        if left:
            missing.append(check.reason.format(len(left), len(expected)))
            names = package_labels(list(dict.fromkeys((entry.name, entry.version) for entry in left)))
            found.append(Finding("no_revisado", check.code, check.title, "", check.action, names))

    twice: Set[Entry] = set()
    checked, malicious, found, matches = _reports(_rows(replies.replies, Reply, set(entries), twice, missing), today)
    checked -= twice
    title = f"Paquetes en OSV: {len(checked)} de {len(entries)} revisados; {malicious} maliciosos"
    found.insert(0, Finding("info", "osv_coverage", title, "", ""))
    undone(OSV, entries, checked)

    twice, dated = set(), set()
    for entry, published in _rows(replies.publications, Publication, set(direct), twice, missing):
        day = _day(published, today)
        if day:
            dated.add(entry)
        if day and (today - day).days < 7:
            found.append(Finding("aviso", "package_new", "Versión publicada hace menos de 7 días", "", WAIT,
                                 package_label(entry.name, entry.version), str(day)))
    undone(DATE, direct, dated - twice)
    dated_count = len(dated - twice)

    domains, candidates, code_count = (), (), 0
    if code:
        twice = set()
        inspected, domains, candidates = _domains(_rows(replies.code, Code, set(entries), twice, missing))
        undone(CODE, entries, inspected - twice)
        code_count = len(inspected - twice)
    return Assessment(tuple(found), (len(checked), len(entries)), malicious, tuple(dict.fromkeys(missing)),
                      tuple(domains), tuple(candidates), tuple(matches), (dated_count, len(direct)),
                      (code_count, len(entries)), not code)
