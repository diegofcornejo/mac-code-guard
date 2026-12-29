"""Salida en un único bucle de la Mac, sin escucha propia ni acceso al contenido.

El adaptador crea un Peer por canal privado autenticado, nunca a partir de la IP ni de datos de la VM.
Llama a serve una vez por análisis; solo el coordinador abre y cierra fases. Llama a poll también en
reposo y a revoke al cancelar o salir. Las operaciones inyectadas deben respetar el plazo y la señal
de Run, sin reentrar en el bucle. resolve devuelve todas las IP del nombre absoluto, sin sufijos locales.
connect recibe solo IP numérica y puerto; devuelve el cierre del flujo. stop deshabilita el canal.

Por petición HTTP o CONNECT, request recibe dos autoridades independientes (destino y único Host),
ambas con puerto explícito. El adaptador rechaza mensajes ambiguos antes de separarlas. No reutiliza
el flujo para otra petición. Por cada bloque, antes de reenviarlo, llama a transfer con su longitud
real; False prohíbe el bloque entero. finish al terminar. Si incomplete, falta cobertura en el informe.
"""
import threading
import time
from typing import Callable, NamedTuple, Optional

from egress import NonPublic, Resolver, host_name, target
from protocol import Phase, Run

GB = 1_000_000_000
MAX_EVENTS = 5000
Close = Callable[[], None]


class Network(NamedTuple):
    resolve: Resolver
    connect: Callable[[str, int], Close]
    stop: Close


class Peer:
    def __init__(self, run: Run):
        self.run = run
        self.used = False


class Event(NamedTuple):
    phase: Phase
    name: str
    result: str
    sent: int = 0
    received: int = 0


def _authority(text):
    if type(text) is not str or len(text) > 259:
        raise ValueError
    host, _, port = text.rpartition(":")
    if not port.isascii() or not port.isdigit() or len(port) > 5 or port.startswith("0"):
        raise ValueError
    if ":" in host:
        if not host.startswith("[") or not host.endswith("]"):
            raise ValueError
        host = host[1:-1]
    return host_name(host), int(port)


class Gateway:
    def __init__(self, run: Run, peer: Peer, network: Network):
        if type(peer) is not Peer or peer.run is not run or peer.used:
            raise ValueError
        peer.used = True
        self._run, self._peer, self._network = run, peer, network
        self._phase = None
        self._flows = {}
        self._events = []
        self._lock = threading.RLock()
        self.incomplete = False
        self._revoked = False
        for key, maximum in (("read_bytes", GB), ("install_bytes", 2 * GB)):
            balance = run.budgets.setdefault(key, maximum)
            if type(balance) is not int or not 0 <= balance <= maximum:
                self.incomplete = True
                self.revoke()
                break

    @property
    def events(self):
        with self._lock:
            return tuple(self._events)

    def poll(self) -> bool:
        with self._lock:
            if self._revoked:
                return False
            if self._run.cancelled() or not time.monotonic() < self._run.deadline:
                self.incomplete = True
                self.revoke()
                return False
            return True

    def open(self, phase: Phase) -> bool:
        with self._lock:
            if not self.poll() or self._phase is not None or phase not in ("fetch", "read", "packages", "install"):
                return False
            self._key = "install_bytes" if phase == "install" else "read_bytes"
            if not self._run.budgets[self._key]:
                return False
            self._phase = phase
            return True

    def _stop(self, close):
        try:
            close()
        except Exception:
            self.incomplete = True
            self.revoke()

    def _finish(self, tunnel, result):
        index, close = self._flows.pop(tunnel)
        self._events[index] = self._events[index]._replace(result=result)
        self._stop(close)

    def finish(self, tunnel):
        with self._lock:
            if self.poll() and tunnel in self._flows:
                self._finish(tunnel, "ok")

    def close(self):
        with self._lock:
            self._phase = None
            while self._flows:
                self._finish(next(iter(self._flows)), "revoked" if self._revoked else "closed")

    def revoke(self):
        with self._lock:
            if not self._revoked:
                self._revoked = True
                self.close()
                self._stop(self._network.stop)

    def request(self, peer: Peer, authority: str, host: str) -> Optional[object]:
        with self._lock:
            if not self.poll() or peer is not self._peer or self._phase is None:
                return None
            if len(self._events) >= MAX_EVENTS or len(self._flows) >= 128:
                self.incomplete = True
                self.revoke()
                return None
            name = ""
            try:
                name, port = _authority(authority)
                valid = port in (80, 443) and (name, port) == _authority(host)
            except ValueError:
                valid = False
            if not self._run.budgets[self._key]:
                self._events.append(Event(self._phase, name, "limit"))
                self.incomplete = True
                self.close()
                return None
            if not valid:
                self._events.append(Event(self._phase, name, "invalid"))
                return None
            index = len(self._events)
            event = Event(self._phase, name, "pending")
            self._events.append(event)
        result = "open"
        close = None
        try:
            endpoint = target(name, port, self._network.resolve)
            if not self.poll():
                result = "revoked"
            else:
                close = self._network.connect(endpoint.ip, endpoint.port)
                if not callable(close):
                    result = "error"
        except NonPublic:
            result = "nonpublic"
        except Exception:
            # Ni las excepciones del transporte ni las autoridades originales salen en el registro.
            result = "error"
        with self._lock:
            current = self._events[index] if index < len(self._events) else None
            if current is None or current.result != "pending":
                if callable(close):
                    self._stop(close)
                return None
            if result == "open":
                if not self.poll():
                    if callable(close):
                        self._stop(close)
                    self._events[index] = event._replace(result="error")
                    self.incomplete = True
                    return None
                tunnel = object()
                self._flows[tunnel] = index, close
                self._events[index] = event._replace(result="open")
                return tunnel if self.poll() else None
            if result == "error":
                self.incomplete = True
                self.revoke()
            if not self.poll() and result != "nonpublic":
                result = "revoked"
            self._events[index] = event._replace(result=result)
            return None

    def transfer(self, tunnel, *, sent: int = 0, received: int = 0) -> bool:
        with self._lock:
            if not self.poll() or tunnel not in self._flows:
                return False
            index, close = self._flows[tunnel]
            event = self._events[index]
            if any(type(n) is not int or not 0 <= n < 2**63 for n in (sent, received)) or event.sent + sent >= 2**63:
                self._finish(tunnel, "invalid")
                self.incomplete = True
                return False
            remaining = self._run.budgets[self._key]
            if not remaining or received > remaining:
                self._run.budgets[self._key] = 0
                self.incomplete = True
                self._finish(tunnel, "limit")
                self.close()
                return False
            self._run.budgets[self._key] -= received
            self._events[index] = event._replace(sent=event.sent + sent, received=event.received + received)
            return True

    def finish(self, tunnel):
        with self._lock:
            if self.poll() and tunnel in self._flows:
                self._finish(tunnel, "ok")

    def close(self):
        with self._lock:
            self._phase = None
            while self._flows:
                self._finish(next(iter(self._flows)), "revoked" if self._revoked else "closed")

    def revoke(self):
        with self._lock:
            if not self._revoked:
                self._revoked = True
                self.close()
                self._stop(self._network.stop)

    def request(self, peer: Peer, authority: str, host: str) -> Optional[object]:
        if not self.poll() or peer is not self._peer or self._phase is None:
            return None
        if len(self._events) >= MAX_EVENTS or len(self._flows) >= 128:
            self.incomplete = True
            self.revoke()
            return None
        name = ""
        try:
            name, port = _authority(authority)
            valid = port in (80, 443) and (name, port) == _authority(host)
        except ValueError:
            valid = False
        if not self._run.budgets[self._key]:
            self._events.append(Event(self._phase, name, "limit"))
            self.incomplete = True
            self.close()
            return None
        if not valid:
            self._events.append(Event(self._phase, name, "invalid"))
            return None

        # La revocación puede borrar la fase mientras se resuelve el nombre.
        index = len(self._events)
        event = Event(self._phase, name, "pending")
        self._events.append(event)
        try:
            endpoint = target(name, port, self._network.resolve)
            if not self.poll():
                self._events[index] = event._replace(result="revoked")
                return None
            close = self._network.connect(endpoint.ip, endpoint.port)
            if not callable(close):
                self._events[index] = event._replace(result="error")
                self.incomplete = True
                self.revoke()
                return None
        except NonPublic:
            result = "nonpublic"
        except Exception:
            # Ni las excepciones del transporte ni las autoridades originales salen en el registro.
            result = "error"
        else:
            tunnel = object()
            self._flows[tunnel] = index, close
            self._events[index] = event._replace(result="open")
            return tunnel if self.poll() else None
        if not self.poll() and result != "nonpublic":
            result = "revoked"
        self._events[index] = event._replace(result=result)
        return None

    def transfer(self, tunnel, *, sent: int = 0, received: int = 0) -> bool:
        if not self.poll() or tunnel not in self._flows:
            return False
        index, _ = self._flows[tunnel]
        event = self._events[index]
        if any(type(n) is not int or not 0 <= n < 2**63 for n in (sent, received)) or event.sent + sent >= 2**63:
            self._finish(tunnel, "invalid")
            self.incomplete = True
            return False
        remaining = self._run.budgets[self._key]
        if not remaining or received > remaining:
            self._run.budgets[self._key] = 0
            self.incomplete = True
            self._finish(tunnel, "limit")
            self.close()
            return False
        self._run.budgets[self._key] -= received
        self._events[index] = event._replace(sent=event.sent + sent, received=event.received + received)
        return True


def serve(run: Run, peer: Peer, network: Network) -> Gateway:
    return Gateway(run, peer, network)
