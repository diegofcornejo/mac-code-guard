"""El observador de la instalación, fuera del alcance de lo observado. Contrato simulado.

En la imagen real lo registra un componente aparte del código vigilado (como fanotify desde fuera del
contenedor), al que el instalador no puede apagar. Aquí se simula su contrato: un flujo de eventos con
la genealogía de los procesos (por identidad de creación, no por un pid que se recicla), sus accesos a
archivos fuera del proyecto y sus conexiones. Si el flujo pierde eventos o se corta, la instalación se
detiene y queda incompleta: quien la coordina exige revisión.
"""
import time
from typing import Iterable, NamedTuple, Protocol, Tuple

from protocol import INCOMPLETE, Run

# Trampas sintéticas de §6.3: archivos falsos fuera del proyecto, sin valor real. Una lectura cuenta;
# listar la carpeta, no. No se pone trampa en la configuración de npm, que el gestor lee siempre.
TRAP_ROOTS = (
    "~/.ssh/", "~/.aws/", "~/.config/git/", "~/.config/google-chrome/", "~/.config/BraveSoftware/",
    "~/.local/share/keyrings/", "~/.bitcoin/", "~/.ethereum/", "~/.gnupg/",
)
TRAP_FILES = ("~/.git-credentials", "~/.netrc", "~/otro-proyecto/.env")
SSH_ROOTS = ("~/.ssh/",)  # ssh la abre para que git baje una dependencia: eso no es leer la trampa
# Dónde algo que se escribe arranca solo: un proceso que queda vivo o una escritura aquí es persistencia.
AUTOSTART_ROOTS = (
    "~/.config/autostart/", "~/.config/systemd/user/", "/etc/systemd/system/", "/etc/cron.d/",
    "~/.bashrc", "~/.profile", "~/.zshrc",
)


class Event(NamedTuple):
    kind: str        # "spawn" | "exit" | "access" | "connect" | "end"
    seq: int = 0     # la posición del observador: un hueco es una pérdida
    proc: int = 0    # identidad de creación, única y monotónica
    pid: int = 0     # pid del sistema, reciclable (solo en spawn)
    parent: int = 0  # proc del creador (spawn)
    program: str = ""   # el ejecutable (spawn)
    path: str = ""      # la ruta (access)
    mode: str = ""      # "list", "read" o "write" (access)
    name: str = ""      # el destino (connect)
    package: str = ""   # el paquete, si se sabe


class ObserverLost(Exception):
    """El observador perdió eventos o se cayó: la instalación se detiene y exige revisión."""


class Batch(NamedTuple):
    events: Tuple[Event, ...]
    coverage: Tuple[int, int]  # raíces instaladas y previstas
    complete: bool             # la instalación terminó y el observador no perdió nada
    missing: Tuple[str, ...]
    left_out: Tuple[str, ...] = ()  # carpetas de JavaScript que quedaron sin instalar


class Tools(Protocol):
    """Adaptador de confianza de la imagen, no datos declarados por el proyecto. Simula a la vez al
    gestor y al observador que lo vigila: cada operación respeta plazo, cancelación y saldos de `run`
    o falla."""
    def pinned(self, program: str, version: str, run: Run) -> bool:
        """Identidad verificada del gestor en la imagen."""
        ...

    def install(self, root: "Root", manager: str, run: Run) -> Iterable[Event]:
        """Corre el gestor fijado con los scripts habilitados, bajo el observador. Produce los eventos
        en orden y termina con Event(kind="end"). Lanza ObserverLost o termina sin «end» si el
        observador se pierde."""
        ...


def _check(run: Run) -> None:
    if run.cancelled() or not time.monotonic() < run.deadline:
        raise TimeoutError


def _valid(event: object) -> Event:
    if type(event) is not Event or event.kind not in ("spawn", "exit", "access", "connect"):
        raise ValueError
    if type(event.seq) is not int or event.seq <= 0 or type(event.proc) is not int or event.proc <= 0:
        raise ValueError
    if any(type(value) is not str for value in (event.program, event.path, event.mode, event.name, event.package)):
        raise ValueError
    return event


def _events(stream, run: Run):
    """Los eventos de una instalación, con la secuencia seguida y el final obligatorio. Un hueco en la
    secuencia, un evento mal hecho o un corte sin «end» es el observador perdido. Se entregan de a uno:
    lo que ya se vio queda en manos de quien llama aunque después el observador se pierda."""
    expected = 1
    for event in stream:
        _check(run)
        if type(event) is Event and event.kind == "end":
            if event.seq != expected - 1:  # el total tiene que ser el de los eventos que hubo
                raise ObserverLost
            return
        event = _valid(event)
        if event.seq != expected:
            raise ObserverLost
        expected += 1
        yield event
    raise ObserverLost  # terminó sin el final: el observador se cayó


def observe(plan, run: Run, tools: Tools) -> Batch:
    """Corre la instalación de cada raíz bajo un solo plazo. Si el observador se pierde o se acaba el
    tiempo, lo que ya se vio se conserva y la fase queda incompleta: nunca limpia."""
    events, done, missing = [], [], []
    complete = False
    try:
        if plan.applies is not True and not plan.roots:
            return Batch((), (0, 0), True, (), plan.left_out)
        for root in plan.roots:
            _check(run)
            if tools.pinned(root.manager, "", run) is not True:
                raise ValueError
            events.extend(_events(tools.install(root, root.manager, run), run))
            done.append(root.folder)
            _check(run)
        complete = True
    except TimeoutError:
        missing.append("Se agotó el tiempo de la instalación vigilada.")
    except ObserverLost:
        missing.append("El observador dejó de registrar: no se sabe qué hizo la instalación.")
    except Exception:
        missing.append("La instalación no terminó.")
    if not complete and INCOMPLETE["install"] not in missing:
        missing.insert(0, INCOMPLETE["install"])
    return Batch(tuple(events), (len(done), len(plan.roots)), complete, tuple(dict.fromkeys(missing)), plan.left_out)
