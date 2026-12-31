"""Resultados del canal de control. Nunca se mezclan con la salida o los errores del proyecto."""
import os
import re
from typing import BinaryIO, Callable, Dict, Iterable, Iterator, List, Literal, NamedTuple, Optional, Sequence, Tuple, Union

import findings
from findings import Finding
from reader import Raw

Phase = Literal["fetch", "read", "packages", "install"]
MAX_MESSAGE = 64 * 1024
MAX_MESSAGES = 50_000
MAX_BYTES = 16 * 1024 * 1024
INCOMPLETE = {
    "fetch": "No se terminó de descargar el repositorio.",
    "read": "No se terminó de leer el repositorio.",
    "packages": "No se terminó de revisar los paquetes.",
    "install": "No se terminó de instalar.",
}


class Run:
    """La Mac comparte el plazo monotónico y los saldos entre intentos de la misma fase."""

    def __init__(self, engine: str, deadline: float, budgets: Dict[str, int], cancelled: Callable[[], bool]):
        self.id = os.urandom(16).hex()
        self.engine = engine
        self.deadline = deadline
        self.budgets = budgets
        self.cancelled = cancelled


class Revision(NamedTuple):
    commit: str


class Package(NamedTuple):
    name: str
    version: str


class Process(NamedTuple):
    pid: int


class Batch(NamedTuple):
    """Cobertura del canal: registros validados, no prueba de que la fase haya hecho su trabajo."""
    phase: Phase
    data: Sequence[Union[Raw, Revision, Package, Process]]
    found: List[Finding]
    missing: List[str]

    @property
    def coverage(self) -> int:
        return len(self.data)


class Vulnerability(NamedTuple):
    ecosystem: str
    package: str
    version: str
    identifier: str
    severity: str  # critical, high, medium, low o unknown
    published: str  # fecha ISO o vacío
    title: str
    link: str
    malware: bool = False
    source: str = "OSV"


class CoverageDetail(NamedTuple):
    dates_checked: int = 0
    dates_total: int = 0
    code_checked: int = 0
    code_total: int = 0
    code_omitted: bool = False
    install_status: str = "omitted"  # omitted, complete, unavailable, not_authorized, not_applicable, error, incomplete
    install_reason: str = ""
    traffic_incomplete: bool = False


class Report(NamedTuple):
    """Solo la Mac lo arma. Las fases pedidas figuran desde el principio, inicialmente sin completar."""
    address: str
    branch: str
    commit: str
    phases: Dict[Phase, bool]
    found: Sequence[Finding] = ()
    missing: Sequence[str] = ()
    unchecked: Sequence[str] = ()
    installed: bool = False
    coverage: Tuple[int, int] = (0, 0)  # paquetes comprobados y total
    candidates: Sequence[str] = ()
    vulnerabilities: Sequence[Vulnerability] = ()
    coverage_detail: Optional[CoverageDetail] = None


def _revision(commit: str) -> bool:
    return bool(re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", commit) and commit.strip("0"))


def effective_missing(report: Report) -> List[str]:
    """Lo que falta para mostrar el informe y decidir su conclusión, con lo que el transporte pudo
    entregar incompleto además de `report.missing`: un commit sin forma hexadecimal, la cobertura de
    paquetes y las fases sin completar. Quien use el análisis por su código de salida debe concluir
    con esta lista, no con `report.missing` solo, para no llamar limpio a un análisis incompleto.
    """
    missing = list(report.missing)
    if not _revision(report.commit):
        missing.append("No se pudo identificar la versión del repositorio.")
    checked, total = report.coverage
    if checked != total or checked < 0:
        missing.append("No se pudieron comprobar todos los paquetes.")
    for phase, reason in INCOMPLETE.items():
        if phase == "install" and phase not in report.phases and not report.installed:
            continue
        if report.phases.get(phase) is not True or phase == "install" and not report.installed:
            if reason not in missing:
                missing.append(reason)
    return missing


def report_text(report: Report, colors: bool) -> str:
    missing = effective_missing(report)
    commit = report.commit if _revision(report.commit) else ""
    return findings.as_text(report.address, commit or "desconocida", report.found, missing, report.installed,
                            report.unchecked, colors, branch=report.branch)


def control_lines(phase: Phase, stream: BinaryIO) -> Iterator[bytes]:
    """Solo para el descriptor de control. Acotar antes de reservar, no después de leer hasta el salto."""
    limit = findings.MAX_LINE if phase == "read" else MAX_MESSAGE
    remaining, messages = MAX_BYTES, MAX_MESSAGES
    while True:
        line = stream.readline(limit + 1)
        if not line:
            return
        yield line
        if len(line) > limit:
            return
        if phase != "read":
            remaining -= len(line)
            messages -= 1
            # Al llegar justo al límite solo se reanuda para comprobar EOF después de un fin.
            limit = min(MAX_MESSAGE, remaining) if messages else 0


def _bounded(phase: Phase, lines: Iterable[bytes], missing: List[str]) -> Iterator[bytes]:
    limit = findings.MAX_LINE if phase == "read" else MAX_MESSAGE
    try:
        for line in lines:
            if type(line) is not bytes or not line or len(line) > limit:
                break
            yield line
        else:
            return
    except Exception:
        # También puede fallar el transporte después del fin. Su error puede contener datos privados.
        pass
    missing.append(INCOMPLETE[phase])


def _end_size(phase: Phase, total: int) -> int:
    """JSON v1 en ASCII sin espacios, incluido el salto de línea."""
    return len(f'{{"v":1,"phase":"{phase}","kind":"end","total":{total}}}\n')


def _record(phase: Phase, value: Dict[str, object]) -> Union[Revision, Package, Process]:
    if phase == "fetch" and value.keys() == {"kind", "commit"} and value["kind"] == "revision":
        commit = value["commit"]
        if isinstance(commit, str) and _revision(commit):
            return Revision(commit)
    if phase == "packages" and value.keys() == {"kind", "name", "version"} and value["kind"] == "package":
        name, version = value["name"], value["version"]
        if (isinstance(name, str) and re.fullmatch(r"(?:@[a-z0-9_-]+/)?[a-z0-9_-][a-z0-9_.-]*", name)
                and len(name) <= 214 and isinstance(version, str) and re.fullmatch(r"[0-9][0-9A-Za-z.+-]{0,127}", version)):
            return Package(name, version)
    if phase == "install" and value.keys() == {"kind", "pid"} and value["kind"] == "process":
        pid = value["pid"]
        if type(pid) is int and 0 < pid <= 4194304:
            return Process(pid)
    raise ValueError("resultado desconocido")


def receive(phase: Phase, lines: Iterable[bytes], status: int) -> Batch:
    """Recibe líneas ya acotadas (control_lines). Un fin válido necesita además EOF y salida normal."""
    if phase not in INCOMPLETE:
        raise ValueError("fase desconocida")
    missing: List[str] = []
    stream = _bounded(phase, lines, missing)
    if phase == "read":
        raws, reasons = findings.accept(stream)
        missing.extend(reasons)
        # Conservar los originales para incorporar después las notas sobre dominios con explain.
        batch = Batch(phase, raws, findings.explain(raws, ()), missing)
    else:
        records: List[Union[Revision, Package, Process]] = []
        ended = False
        remaining = MAX_BYTES
        for line in stream:
            if ended:
                ended = False
                break
            remaining -= len(line)
            if remaining < 0 or not line.endswith(b"\n") or b"\n" in line[:-1]:
                break
            try:
                value = findings.control_object(line, MAX_MESSAGE)
                if type(value.get("v")) is not int or value.pop("v") != 1 or value.pop("phase", None) != phase:
                    break
                if value.get("kind") == "end":
                    total = value.get("total")
                    ended = (value.keys() == {"kind", "total"} and type(total) is int and total == len(records)
                             and (phase == "packages" or total > 0))
                    if not ended:
                        break
                elif phase == "fetch" and records:
                    break
                else:
                    records.append(_record(phase, value))
                    if len(records) >= MAX_MESSAGES or remaining < _end_size(phase, len(records)):
                        break  # falta el fin y ya no cabe; no pedir otro elemento al transporte
            except (ValueError, RecursionError):
                break
        if not ended and not missing:
            missing.append(INCOMPLETE[phase])
        batch = Batch(phase, records, [], missing)
    if (type(status) is not int or status != 0) and INCOMPLETE[phase] not in missing:
        missing.append(INCOMPLETE[phase])
    return batch
