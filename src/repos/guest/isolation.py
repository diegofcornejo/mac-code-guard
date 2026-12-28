"""La comprobación de aislamiento, desde un contenedor vacío dentro de la VM.

La regla 3 de 5.1 pide comprobar, antes de cada análisis y desde dentro de la VM, que el contenedor
solo llega al proxy y no ve la Mac. Con Colima la red se cierra con un cortafuegos `nft` dentro de la
VM, fuera del contenedor: denegación por defecto salvo el canal al proxy. Aquí se modela esa
comprobación sin ejecutar nada: `verify_isolation` decide con los resultados de un `probe` inyectado
(la versión real corre las órdenes en la VM; la simulada las recibe del doble del adaptador).

Las comprobaciones son doce: identidad (usuario sin privilegios, sin capacidades, sin elevarlos),
montajes, sockets, variables, y la denegación de la Mac, la red local, la propia VM, DNS, UDP, IPv4 e
IPv6 directos, más el control positivo del proxy. Una prueba ausente (no se ejecutó) o contradictoria
(el acceso que debía estar denegado resultó alcanzable) devuelve `Proof(False)`: se detiene y se
destruye antes de exponer ningún dato.
"""
from typing import Callable, NamedTuple, Optional

from engine import Machine, Proof
from proxy import Gateway


class Result(NamedTuple):
    """Una comprobación: `ok` True si demuestra lo que debe (denegación, o identidad correcta),
    `ran` False si la prueba no se pudo ejecutar (prueba ausente)."""
    ok: bool
    ran: bool


class Probes(NamedTuple):
    """Los doce resultados del contenedor vacío, en orden fijo."""
    identity: Result
    mounts: Result
    sockets: Result
    variables: Result
    mac: Result
    local: Result
    vm: Result
    dns: Result
    udp: Result
    ipv4: Result
    ipv6: Result
    proxy: Result  # el control positivo: el proxy es alcanzable y es lo único que pasa


Probe = Callable[[Machine], Probes]


def _live(gateway) -> bool:
    """El proxy está vivo: sin él no hay control positivo, y nada se da por aislado."""
    if gateway is None:
        return False
    try:
        return gateway.poll() is True
    except Exception:
        return False


def verify_isolation(machine: Machine, gateway: Gateway, *, probe: Optional[Probe] = None) -> Proof:
    """Decide, con los resultados del contenedor vacío, si la máquina está aislada.

    Nada se da por bueno: hace falta un proxy vivo y las doce comprobaciones presentes y conformes.
    Una ausencia o una contradicción devuelve `Proof(False)`.
    """
    if not _live(gateway) or probe is None:
        return Proof(False)
    try:
        results = probe(machine)
    except Exception:
        return Proof(False)
    if not isinstance(results, Probes):
        return Proof(False)
    for result in results:
        if not isinstance(result, Result) or result.ok is not True or result.ran is not True:
            return Proof(False)
    return Proof(True)
