"""Lo que hizo la instalación vigilada: hallazgos, cobertura y candidatos a bloqueo.

Correlaciona lo que registró el observador (guest/watch.py) con lo que vio el proxy (proxy.py): si el
proceso que leyó una trampa, o uno que él inició, es el que después se conectó a un dominio, ese
dominio se ofrece para bloquear, con su motivo. Nunca se propone bloquear un registro de paquetes,
una descarga conocida, una dirección, un servicio compartido ni uno de paso, y en un alojamiento
compartido solo el nombre exacto del inquilino. Bloquear no es automático: siempre hay un botón.
"""
import contextlib
import ipaddress
from datetime import date
from functools import lru_cache
from typing import Dict, NamedTuple, Optional, Tuple

from domain_checks import own_names
from domains import is_shared, kind_of, known_names, registrable
from findings import Finding, RUN_AWAY
from guest.watch import AUTOSTART_ROOTS, SSH_ROOTS, TRAP_FILES, TRAP_ROOTS, Batch, Event

# Registros y descargas conocidas: a dónde una instalación normal va sin que se le pregunte. Lista
# cerrada, como las demás del código. No son trampas: son el destino legítimo de un gestor.
REGISTRIES = frozenset({"registry.npmjs.org", "registry.yarnpkg.com", "npm.pkg.github.com"})
DOWNLOADS = frozenset({
    "github.com", "codeload.github.com", "objects.githubusercontent.com", "raw.githubusercontent.com",
    "api.github.com", "nodejs.org", "gitlab.com", "bitbucket.org",
})

LOOK = "Mira a dónde se conecta antes de clonarlo."

TRAP_READ = ("La instalación leyó un archivo privado de la cuenta simulada",
             "Un proceso de la instalación abrió y leyó un archivo que no era suyo: una llave, una "
             "credencial o una billetera. Un proyecto normal no lo hace.", RUN_AWAY)
PRIVATE = ("La instalación intentó llegar a una dirección privada",
           "Trató de conectarse a una dirección privada, local o de la Mac. Un proyecto normal no lo hace.", RUN_AWAY)
PERSISTENCE = ("La instalación dejó algo corriendo",
               "Dejó un proceso activo o escribió donde algo arranca solo al terminar. Un proyecto normal no lo hace.",
               RUN_AWAY)
UNKNOWN = ("La instalación se conectó a un servidor que no es un registro de paquetes",
           "Se conectó a un sitio que no es un registro de paquetes ni un sitio de descargas conocido.", LOOK)


class Traffic(NamedTuple):
    """Una conexión que vio el proxy, con lo que se sabe del destino. `created` es la fecha simulada
    del dominio, si se conoce; sale del registro oficial, no de esta simulación."""
    name: str
    result: str            # "open", "nonpublic", "invalid", "error", "limit", "revoked" o "closed"
    created: Optional[date] = None


class Candidate(NamedTuple):
    name: str    # el nombre exacto a bloquear: el registrable, o el inquilino en un alojamiento compartido
    reason: str  # el motivo, una línea limpia: fecha, trampa, repositorio y paquete


class Activity(NamedTuple):
    found: Tuple[Finding, ...]
    coverage: Tuple[int, int]   # raíces instaladas y previstas
    candidates: Tuple[Candidate, ...]
    missing: Tuple[str, ...]


@lru_cache(maxsize=1)
def _known() -> frozenset:
    """Los dominios de malware conocido. Aquí solo sirven para `kind_of`; si falta una lista se sigue."""
    known = frozenset()
    for names in (known_names, own_names):
        with contextlib.suppress(OSError, ValueError):
            known |= names()
    return known


def _is_ip(name: str) -> bool:
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return False


def _covers(name: str, names: frozenset) -> bool:
    return name in names or any(name.endswith("." + one) for one in names)


def _dest_kind(name: str) -> str:
    """"ip", "registry", "download", "pass_through", "shared" u "unknown"."""
    if _is_ip(name):
        return "ip"
    if _covers(name, REGISTRIES):
        return "registry"
    if _covers(name, DOWNLOADS):
        return "download"
    if kind_of(name, _known()) == "pass_through":
        return "pass_through"
    return "shared" if is_shared(name) else "unknown"


def _is_trap_path(path: str) -> bool:
    return path in TRAP_FILES or any(path.startswith(root) for root in TRAP_ROOTS)


def _is_ssh(path: str) -> bool:
    return any(path.startswith(root) for root in SSH_ROOTS)


def _is_autostart(path: str) -> bool:
    return any(path.startswith(root) for root in AUTOSTART_ROOTS)


def _clean(text: object, limit: int = 200) -> str:
    """En una línea, sin nada que mueva el cursor ni engañe. El motivo nunca llega a /etc/hosts."""
    return "".join(ch for ch in " ".join(str(text).split()) if ch.isprintable())[:limit]


def _domain(name: str) -> str:
    text = _clean(name, 120)
    return text if _is_ip(text) else text.replace(".", "[.]")


def _finding(level, code, title, detail, action, what) -> Finding:
    return Finding(level, code, title, detail, action, what)


def _unknown(name: str, created: Optional[date]) -> Finding:
    detail = UNKNOWN[1] + (f" El dominio se creó el {created}." if created is not None else "")
    return _finding("aviso", "unknown_destination", UNKNOWN[0], detail, UNKNOWN[2], _domain(name))


def _ancestors(proc: int, parent: Dict[int, int]):
    """El proceso y sus creadores, subiendo la genealogía conocida. Se corta ante un hueco o un ciclo."""
    seen = set()
    while proc:
        if proc in seen:
            return
        seen.add(proc)
        yield proc
        proc = parent.get(proc, 0)


def _ssh_for_git(proc: int, program: Dict[int, str], parent: Dict[int, int]) -> bool:
    """`ssh` abriendo su llave para que git baje una dependencia: el ssh tiene que venir de un git.

    Un instalador que lance `ssh` (o un binario que se llame así) para leer la trampa no queda exento:
    solo el acceso de un ssh cuya genealogía incluye un git es el normal de «porque git pidió una
    dependencia» (§6.3)."""
    return program.get(proc) == "ssh" and any(program.get(anc) == "git" for anc in _ancestors(proc, parent))


def _linked_reader(connector: int, trap_readers: Dict[int, Tuple[str, int]], parent: Dict[int, int]):
    """La trampa que leyó el conector, o uno de sus creadores, y cuándo. None si no se sabe."""
    for anc in _ancestors(connector, parent):
        if anc in trap_readers:
            path, seq = trap_readers[anc]
            return anc, path, seq
    return None, None, None


def motive(*, created=None, trap: str = "", repository: str = "", package: str = "") -> str:
    """El motivo de un bloqueo, limpio. Se prepara aquí y nunca se escribe en ninguna lista: el
    programa de root lo valida otra vez cuando la persona confirma."""
    pieces = []
    if created is not None:
        pieces.append(str(created))
    if trap:
        pieces.append("leyó " + _clean(trap, 80))
    if repository:
        pieces.append("repositorio " + _clean(repository, 80))
    if package:
        pieces.append("paquete " + _clean(package, 80))
    return _clean(", ".join(pieces), 200)


def interpret(events, traffic, *, repository: str = "", today: Optional[date] = None) -> Activity:
    if type(events) is not Batch:
        events = Batch((), (0, 0), False, ())
    rows = events.events if type(events.events) is tuple else ()

    # La genealogía, por identidad de creación: un pid reciclado no confunde al que leyó con el que conecta.
    parent, program, spawned, exited = {}, {}, set(), set()
    for event in rows:
        if type(event) is not Event:
            continue
        if event.kind == "spawn":
            parent[event.proc] = event.parent
            program[event.proc] = event.program
            spawned.add(event.proc)
        elif event.kind == "exit":
            exited.add(event.proc)

    found = []
    missing = list(events.missing)
    trap_readers: Dict[int, Tuple[str, int]] = {}
    connects = []
    for event in rows:
        if type(event) is not Event:
            continue
        if event.kind == "access":
            if event.mode == "write" and _is_autostart(event.path):
                found.append(_finding("alerta", "persistence", PERSISTENCE[0],
                                      PERSISTENCE[1] + f" Escribió en «{_clean(event.path, 80)}».",
                                      PERSISTENCE[2], ""))
            elif event.mode == "read" and _is_trap_path(event.path):
                # Listar no es leer, y ssh abriendo la llave para que git baje una dependencia tampoco.
                if _is_ssh(event.path) and _ssh_for_git(event.proc, program, parent):
                    continue
                found.append(_finding("alerta", "trap_read", TRAP_READ[0],
                                      TRAP_READ[1] + f" Leyó «{_clean(event.path, 80)}».", TRAP_READ[2], ""))
                trap_readers.setdefault(event.proc, (event.path, event.seq))
        elif event.kind == "connect":
            connects.append((event.seq, event.proc, event.name, event.package))

    if spawned - exited:
        found.append(_finding("alerta", "persistence", *PERSISTENCE, ""))

    # La correlación: cada conexión del observador se junta, en orden, con lo que vio el proxy.
    by_name: Dict[str, list] = {}
    for one in traffic if isinstance(traffic, (tuple, list)) else ():
        if type(one) is Traffic:
            by_name.setdefault(one.name, []).append(one)

    candidates = []
    for _seq, proc, name, package in connects:
        queued = by_name.get(name)
        if queued:
            one = queued.pop(0)
            result, created = one.result, one.created
        else:
            result, created = None, None
        if result == "nonpublic":
            found.append(_finding("alerta", "private_attempt", *PRIVATE, _clean(name, 120)))
        elif result in ("open", "ok"):
            kind = _dest_kind(name)
            if kind not in ("registry", "download"):
                found.append(_unknown(name, created))
                reader, trap, read_seq = _linked_reader(proc, trap_readers, parent)
                exact = registrable(name) if kind not in ("ip", "pass_through") else None
                # La lectura tiene que ir antes del intento, no al revés.
                if reader is not None and read_seq < _seq and exact:
                    candidates.append(Candidate(
                        exact, motive(created=today, trap=trap, repository=repository, package=package)))

    # Lo que el proxy vio y el observador no pudo atribuir a un proceso: se dice, sin botón.
    for name, rest in by_name.items():
        for one in rest:
            if one.result == "nonpublic":
                found.append(_finding("alerta", "private_attempt", *PRIVATE, _clean(name, 120)))
            elif one.result in ("open", "ok") and _dest_kind(name) not in ("registry", "download"):
                found.append(_unknown(name, one.created))

    if not events.complete:
        found.append(Finding("no_revisado", "install_incomplete", "La instalación no se completó",
                             "No se pudo ver todo lo que haría al instalarse.",
                             "Vuelve a analizarlo más tarde.", ""))
    if events.left_out:
        # Las carpetas de JavaScript que quedaron fuera de las tres instaladas no se revisaron: decirlo,
        # para que la conclusión no salga limpia.
        found.append(_finding("no_revisado", "left_out",
                              "Hay carpetas de JavaScript que no se instalaron",
                              "Quedaron fuera de la instalación y no se revisaron: no se sabe qué harían al instalarse.",
                              "Analízalas por separado antes de confiar en el repositorio.",
                              ", ".join(_clean(folder, 80) for folder in events.left_out)))
    return Activity(tuple(found), events.coverage, tuple(candidates), tuple(dict.fromkeys(missing)))
