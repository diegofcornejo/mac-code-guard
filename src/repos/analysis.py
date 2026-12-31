"""Coordina el análisis de un repositorio: descarga, lectura, paquetes e instalación vigilada.

La Mac controla plazos, red, resultados y limpieza. El orden es fijo: comprobar el aislamiento,
descargar, leer y revisar los paquetes, validar lo recibido, instalar si se pidió y el motor lo
permite, y destruir la máquina. Lo que ya se encontró es inmutable: una fase posterior puede
agregar, nunca quitar. Si el aislamiento no se demuestra, no se descarga nada.
"""
import contextlib
import time
from datetime import date, timedelta
from typing import Iterable, NamedTuple, Optional, Protocol, Sequence, Tuple

import activity
import advisories
import checkout
import domain_checks
import findings
import proxy
from address import Address
from engine import Capabilities, Engine, Proof, Receipt, Unusable
from session import Busy, begin, recover
from guest import watch
from guest.install import roots as install_roots
from guest.packages import Inventory
from image import Image
from protocol import Batch, CoverageDetail, Report, Run
from reader import Raw

READ_SECONDS = 300.0    # descarga y lectura, 5 minutos
PACKAGES_SECONDS = 1200.0  # paquetes: revisión y lo añadido después de instalar, 20 minutos
INSTALL_SECONDS = 600.0  # la instalación, 10 minutos
GB = proxy.GB


class Request(NamedTuple):
    address: Address
    install: bool = False
    package_code: bool = False


class Clock(Protocol):
    """El reloj: solo la fecha. El plazo monotónico lo comparte `Run` con las fases."""

    def today(self) -> date:
        ...


class Progress(Protocol):
    """Dice en qué paso va el análisis. Nunca recibe datos del repositorio."""

    def phase(self, name: str) -> None:
        ...

    def failed(self, name: str, text: str) -> None:
        ...

    def omitted(self, name: str, text: str) -> None:
        ...


class Session(Protocol):
    """El puente con la máquina. Devuelve resultados acotados; el adaptador real los trae por el
    canal de control ya validado (`protocol.receive`). Lo concreta `session.Session`."""

    image: Image

    def cancelled(self) -> bool:
        """La señal de cancelación, compartida con `Run`."""
        ...

    def read(self, run: Run) -> Batch:
        """La lectura de la versión fijada: los `Raw` del lector y lo que faltó del canal."""
        ...

    def inventory(self, run: Run) -> Inventory:
        """El inventario de paquetes, sobre el mismo árbol que la lectura."""
        ...

    def collect(self, inventory: Inventory, run: Run, code: bool = True) -> advisories.Batch:
        """OSV, fechas de publicación y dominios del código de los paquetes."""
        ...

    def observe(self, plan, run: Run) -> watch.Batch:
        """La instalación vigilada, con su observador fuera del alcance de lo instalado."""
        ...

    def installed(self, run: Run) -> Optional[Inventory]:
        """Lo que la instalación añadió o cambió respecto del inventario; None si no se puede saber."""
        ...

    def get(self, url: str, seconds: float, limit: int) -> bytes:
        """Descarga de la Mac para RDAP y la lista pública, nunca un dominio encontrado."""
        ...

    def folder(self):
        """La carpeta de datos de la persona, para la lista pública. None si no hay."""
        ...


class Listener(Protocol):
    """El proxy que escucha en la Mac. Se ata al Gateway de este análisis, uno por vez."""

    def attach(self, gateway: proxy.Gateway, peer: proxy.Peer) -> None:
        ...

    def close(self) -> None:
        ...


class Services(NamedTuple):
    engine: Engine
    clock: Clock
    network: proxy.Network
    session: Session
    consent: checkout.Consent
    progress: Progress
    listener: Optional[Listener] = None


class _Abort(Exception):
    """Detener el análisis sin descargar ni instalar más: la razón queda en `missing`."""


def _seen_of(raws: Sequence[Raw]) -> Tuple[domain_checks.Seen, ...]:
    return tuple(domain_checks.Seen(raw.name, raw.path, raw.line, raw.code == "domain", False)
                 for raw in raws if raw.code in ("domain", "domain_aside"))


def _only(first: Sequence[str], second: Iterable[str]) -> Tuple[str, ...]:
    return tuple(dict.fromkeys((*first, *second)))


def analyze(request: Request, services: Services) -> Report:
    """El análisis completo. Nunca se sale con una excepción: lo que falla queda en `missing`."""
    address = request.address
    phases = {"fetch": False, "read": False, "packages": False}
    found, missing, unchecked, candidates = [], [], [], []
    installed, branch, commit = False, "", ""
    coverage = (0, 0)
    matches = []
    dates_checked = dates_total = code_checked = code_total = 0
    code_omitted = False
    install_status, install_reason = "omitted", ""
    traffic_incomplete = False
    machine = None
    gateway = None
    holder = None
    raws, reader_notes = (), ()
    verified_install = False
    try:
        if not isinstance(address, Address) or not isinstance(services, Services):
            raise ValueError
        clock, engine, session = services.clock, services.engine, services.session
        if engine is None:
            missing.append("No hay un motor disponible para analizar repositorios.")
            raise _Abort()

        # Antes de empezar otro análisis, retirar los restos del anterior (solo los propios).
        recovery = recover(engine)
        if not isinstance(recovery, Receipt) or recovery.destroyed is not True:
            missing.append("Quedó una máquina de un análisis anterior que no se pudo retirar ni comprobar que fuera "
                           "de mac-code-guard: revísala a mano antes de empezar otro.")
            raise _Abort()

        _report(services.progress, "comprobación")
        try:
            capabilities = engine.probe()
        except Unusable as error:
            missing.append(str(error))
            raise _Abort()
        if not isinstance(capabilities, Capabilities):
            missing.append("El motor no indicó qué permite, y no se pudo usar.")
            raise _Abort()

        # La instalación se reserva desde el inicio, antes de crear la máquina, para que el motor
        # la cree con la memoria que hará falta (4 GB) y no a mitad de camino.
        budgets = {"read_bytes": GB}
        if request.install:
            budgets["install_bytes"] = 2 * GB
        run = Run("sandbox", time.monotonic() + READ_SECONDS, budgets, session.cancelled)
        try:
            holder = begin(run, engine, image=session.image)
        except Busy:
            missing.append("Ya hay un análisis en curso: no se empezó otro.")
            raise _Abort()
        except Unusable as error:
            missing.append(str(error))
            raise _Abort()
        machine = holder.machine
        if getattr(holder, "has_data", False):
            # La sesión real trae los datos por la máquina que acaba de crear.
            session = holder
        peer = proxy.Peer(run)
        gateway = proxy.serve(run, peer, services.network)
        if services.listener is not None:
            try:
                services.listener.attach(gateway, peer)
            except Exception:
                missing.append("No se pudo abrir el proxy del sandbox.")
                raise _Abort()
        proof = engine.isolate(machine, gateway)
        if not isinstance(proof, Proof) or proof.isolated is not True:
            missing.append("No se pudo demostrar el aislamiento de la máquina: no se descargó el repositorio.")
            raise _Abort()

        _report(services.progress, "descarga")
        problem = _open(gateway, "fetch", "fetch")
        if problem:
            missing.append(problem)
            raise _Abort()
        try:
            revision = checkout.fetch(run, address, engine.transport(machine), services.consent)
        except checkout.CheckoutError as error:
            missing.append(str(error))
            raise _Abort()
        except Exception:
            missing.append("El análisis no terminó.")
            raise _Abort()
        else:
            branch, commit = revision.branch, revision.commit
            missing.extend(revision.missing)
            phases["fetch"] = True
        finally:
            gateway.close()

        _report(services.progress, "lectura")
        read_batch = session.read(run)
        raws = tuple(read_batch.data) if isinstance(read_batch, Batch) else ()
        read_complete = isinstance(read_batch, Batch) and not read_batch.missing
        if not isinstance(read_batch, Batch):
            missing.append("La lectura no llegó completa.")
        else:
            missing.extend(read_batch.missing)
            if read_complete:
                phases["read"] = True

        # El presupuesto de RDAP se comparte entre el proyecto, los paquetes, las conexiones y el
        # delta instalado.
        budget = domain_checks.DateBudget(install=request.install)

        # Los hallazgos del lector se comprometen primero: un fallo posterior no puede perderlos. Se arman
        # al final para que sepan si la instalación comprobó lo que corre al instalar.
        try:
            reader_notes, unchecked = domain_checks.check(
                _seen_of(raws), clock.today(), session.get, session.folder(), budget=budget)
        except Exception:
            reader_notes = ()
            missing.append("No se pudieron comprobar los dominios del repositorio.")

        # Paquetes, acotado: un fallo aquí conserva lo ya encontrado y no autoriza la instalación.
        inventory = Inventory((), ())
        packages_ok = False
        try:
            run.deadline = time.monotonic() + PACKAGES_SECONDS
            _report(services.progress, "paquetes")
            problem = _open(gateway, "packages", "packages")
            if problem:
                missing.append(problem)
                raise _Abort()
            try:
                inventory = session.inventory(run)
                adv_batch = session.collect(inventory, run, request.package_code)
            finally:
                gateway.close()
            assessment = advisories.assess(inventory, adv_batch, clock.today(), request.package_code)
            missing.extend(assessment.missing)
            coverage = assessment.coverage
            matches.extend(assessment.advisories)
            dates_checked, dates_total = assessment.dates
            code_checked, code_total = assessment.code_scanned
            code_omitted = assessment.code_omitted
            if not assessment.missing:
                phases["packages"] = True
            package_notes, package_unchecked = domain_checks.check(
                assessment.domains, clock.today(), session.get, session.folder(),
                candidates=assessment.candidates, budget=budget)
            unchecked = _only(unchecked, package_unchecked)
            found.extend(assessment.found)
            found.extend(findings.explain(assessment.raws, package_notes))
            if not request.package_code:
                found.append(findings.Finding(
                    "info", "package_code_omitted", "No se revisó el código de los paquetes",
                    "No se pidió revisarlo; solo se consultaron OSV y las fechas de publicación.", ""))
            packages_ok = True
        except _Abort:
            pass
        except Exception:
            missing.append("El análisis no terminó.")

        # La instalación no puede alterar lo ya encontrado: se agrega aparte.
        if request.install:
            if capabilities.install is not True:
                install_status = "unavailable"
                found.append(findings.Finding(
                    "info", "install_unavailable", "No se instalaron las dependencias",
                    "Este motor solo lee el repositorio: no puede instalar las dependencias dentro de un "
                    "sandbox, así que no se sabe qué harían al instalarse.", "", ""))
            elif not read_complete or not packages_ok:
                install_status = "not_authorized"
                found.append(findings.Finding(
                    "info", "install_not_authorized", "No se instalaron las dependencias",
                    "No se autorizó la instalación: faltó recibir la lectura completa o terminar de revisar "
                    "los paquetes.", "", ""))
            else:
                plan = install_roots(inventory)
                today = clock.today()
                if plan.applies:
                    run.deadline = time.monotonic() + INSTALL_SECONDS
                    _report(services.progress, "instalación")
                    batch = None
                    install_found, install_missing = len(found), len(missing)
                    problem, refusal = _open_detail(gateway, "install", "install")
                    if problem:
                        install_status = "error"
                        install_reason = _install_reason(refusal)
                        missing.append(problem)
                        _tell(services.progress, "failed", "instalación", problem)
                    else:
                        try:
                            batch = session.observe(plan, run)
                        finally:
                            gateway.close()
                    if batch is not None:
                        phases["install"] = batch.complete
                        installed = batch.complete
                        install_status = "complete" if batch.complete else "incomplete"
                        if not batch.complete:
                            install_reason = "incomplete"
                        connections = [event.name for event in gateway.events
                                       if event.phase == "install" and event.result != "pending"]
                        connection_seen = tuple(domain_checks.Seen(name, "", 0, True, False)
                                                for name in connections)
                        connection_notes, more_unchecked = domain_checks.check(
                            connection_seen, today, session.get, session.folder(), budget=budget, connections=True)
                        unchecked = _only(unchecked, more_unchecked)
                        created = {note.name: today - timedelta(days=note.days) for note in connection_notes
                                   if note.code == "domain_new" and note.days is not None}
                        traffic = [activity.Traffic(event.name, event.result, created.get(event.name))
                                   for event in gateway.events
                                   if event.phase == "install" and event.result != "pending"]
                        seen_activity = activity.interpret(batch, traffic, repository=address.shown, today=today)
                        found.extend(seen_activity.found)
                        missing.extend(seen_activity.missing)
                        candidates.extend(candidate.name for candidate in seen_activity.candidates)
                        # Comparar lo instalado con el inventario, y consultar lo añadido o cambiado.
                        run.deadline = time.monotonic() + PACKAGES_SECONDS
                        delta = session.installed(run)
                        if delta is None:
                            missing.append("No se pudo comparar lo instalado con el inventario del repositorio.")
                        elif delta.entries:
                            changed_batch = None
                            problem = _open(gateway, "packages", "delta")
                            if problem:
                                missing.append(problem)
                            else:
                                try:
                                    changed_batch = session.collect(delta, run, request.package_code)
                                finally:
                                    gateway.close()
                                changed = advisories.assess(delta, changed_batch, clock.today(),
                                                            request.package_code)
                                matches.extend(changed.advisories)
                                changed_notes, changed_unchecked = domain_checks.check(
                                    changed.domains, today, session.get, session.folder(),
                                    candidates=changed.candidates, budget=budget)
                                unchecked = _only(unchecked, changed_unchecked)
                                found.extend(changed.found)
                                found.extend(findings.explain(changed.raws, changed_notes))
                                missing.extend(changed.missing)
                    # Solo con el observador completo, sin alertas ni avisos nuevos y sin faltar datos se
                    # da por comprobado lo que corre al instalar.
                    verified_install = bool(
                        batch is not None and batch.complete is True and installed is True
                        and len(missing) == install_missing
                        and not any(one.level in ("alerta", "aviso") for one in found[install_found:]))
                else:
                    install_status = "not_applicable"
                    found.append(findings.Finding(
                        "info", "install_not_applicable", "No hay dependencias que instalar",
                        "El proyecto no es de JavaScript: no hay nada que instalar.", "", ""))
        else:
            _tell(services.progress, "omitted", "instalación", "El usuario eligió no instalar dependencias")

    except _Abort:
        pass
    except Exception:
        missing.append("El análisis no terminó.")
    finally:
        _report(services.progress, "limpieza")
        if gateway is not None:
            with contextlib.suppress(Exception):
                gateway.revoke()
            traffic_incomplete = bool(getattr(gateway, "incomplete", False))
            if traffic_incomplete:
                missing.append("No se registró completo el tráfico del sandbox.")
        if holder is not None:
            with contextlib.suppress(Exception):
                receipt = holder.close()
                if not isinstance(receipt, Receipt) or receipt.destroyed is not True:
                    missing.append("No se pudo destruir la máquina del análisis.")

    try:
        found[:0] = findings.explain(tuple(raws), reader_notes, verified_install=verified_install)
    except Exception:
        missing.append("El análisis no terminó.")
    shown = address.https if not address.is_ssh else address.ssh
    detail = CoverageDetail(dates_checked, dates_total, code_checked, code_total, code_omitted,
                            install_status, install_reason, traffic_incomplete)
    return Report(shown, branch, commit, phases, tuple(found), tuple(dict.fromkeys(missing)),
                  tuple(dict.fromkeys(unchecked)), installed, coverage, tuple(dict.fromkeys(candidates)),
                  tuple(matches), detail)


_OPEN_FAILED = {
    "fetch": "No se pudo descargar el repositorio",
    "packages": "No se pudieron revisar los paquetes",
    "install": "No se pudieron instalar las dependencias",
    "delta": "No se pudo revisar lo que se instaló",
}
_OPEN_WHY = {
    "cancelled": "se canceló el análisis",
    "deadline": "se agotó el tiempo del paso",
    "budget": "se agotó el límite de datos del paso",
    "revoked": "el tráfico del sandbox ya se había cerrado",
}


def _open_failure(what: str, reason: str) -> str:
    return f"{_OPEN_FAILED[what]}: {_OPEN_WHY.get(reason, 'el análisis no terminó')}."


def _open_detail(gateway, phase: str, what: str) -> Tuple[str, str]:
    try:
        if gateway.open(phase) is True:
            return "", ""
        reason = gateway.refusal
    except Exception:
        reason = ""
    return _open_failure(what, reason), reason


def _open(gateway, phase: str, what: str) -> str:
    return _open_detail(gateway, phase, what)[0]


def _install_reason(refusal: str) -> str:
    return {"deadline": "timeout", "budget": "budget", "cancelled": "cancelled"}.get(refusal, "network_unavailable")


def _report(progress: Progress, name: str) -> None:
    with contextlib.suppress(Exception):
        progress.phase(name)


def _tell(progress: Progress, kind: str, name: str, text: str) -> None:
    method = getattr(progress, kind, None)
    if callable(method):
        with contextlib.suppress(Exception):
            method(name, text)
