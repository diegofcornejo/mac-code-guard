"""Qué puertos de acceso remoto de esta Mac contestan desde la red.

`netstat` no sirve: si la app responsable no es de Apple, macOS le da una lista vacía, también con Acceso total al disco.
`lsof` solo ve los programas de la persona. Por eso primero se mira si el puerto está libre, que es lo normal: si nadie lo
tiene, está cerrado, haya o no una red. Si alguien lo tiene, se llama desde las direcciones de esta Mac que otro equipo puede
usar, porque puede atender solo a esta Mac. No se manda nada, y se cuelga apenas contestan.

Uso: remote_ports.py PUERTO…   (lo que dice ifconfig, por stdin)
Imprime los abiertos, uno por línea. Sale con 0 si se supo cómo están todos, con 1 si no se entendió lo que dice ifconfig,
con 2 si el uso es incorrecto, con 3 si alguno que está en uso no contestó y con 4 si alguno está en uso y la Mac no está en
ninguna red.
"""
import errno
import re
import selectors
import signal
import socket
import sys
import time
from typing import Dict, List, Optional, Set

NOT_UNDERSTOOD = 1
NO_ANSWER = 3
NO_NETWORK = 4
LIMIT = 2.0  # segundos, para todas las llamadas juntas. Lo normal es que contesten en milésimas
MAX_SECONDS = 30  # normalmente tarda menos de uno

ADDRESS = re.compile(r"^[ \t]+inet6? ([0-9a-f.:]+)", re.M)


def is_free(port: int) -> bool:
    """Si nadie lo tiene. Para saberlo se reserva un instante, sin atender a nadie. Con cualquier error, no se da por libre."""
    for family, everywhere in ((socket.AF_INET, "0.0.0.0"), (socket.AF_INET6, "::")):
        try:
            with socket.socket(family) as attempt:
                if family == socket.AF_INET6:
                    attempt.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
                attempt.bind((everywhere, port))
        except OSError:
            return False
    return True


def is_address(text: str) -> bool:
    try:
        socket.inet_pton(socket.AF_INET6 if ":" in text else socket.AF_INET, text)
    except OSError:
        return False
    return True


def addresses(said: str) -> List[str]:
    """Las de esta Mac, según ifconfig, una vez cada una. Un nombre no: Python lo buscaría en internet antes de llamar."""
    return [address for address in dict.fromkeys(ADDRESS.findall(said)) if is_address(address)]


def network_addresses(said: str) -> List[str]:
    """Las que otro equipo puede usar. Las fe80 no: si se llaman desde la misma Mac, no contestan."""
    return [address for address in addresses(said) if address != "::1" and not address.startswith(("127.", "fe80:"))]


def is_open(codes: Set[Optional[int]]) -> Optional[bool]:
    """Qué dicen todas las llamadas a un puerto. None: no se sabe."""
    if 0 in codes:  # puede atender en una sola dirección
        return True
    return False if codes == {errno.ECONNREFUSED} else None


def call(outside: List[str], ports: List[int], limit: float = LIMIT) -> Dict[int, Optional[bool]]:
    """Llama a todos a la vez y dice cómo está cada puerto."""
    codes: Dict[int, Set[Optional[int]]] = {port: set() for port in ports}
    deadline = time.monotonic() + limit
    with selectors.DefaultSelector() as waiting:
        for port in ports:
            for address in outside:
                try:
                    attempt = socket.socket(socket.AF_INET6 if ":" in address else socket.AF_INET)
                except OSError:  # hay demasiadas llamadas a la vez
                    codes[port].add(None)
                    continue
                attempt.setblocking(False)
                code = attempt.connect_ex((address, port))
                if code == errno.EINPROGRESS:
                    waiting.register(attempt, selectors.EVENT_WRITE, port)
                else:
                    attempt.close()
                    codes[port].add(code)
        while waiting.get_map() and time.monotonic() < deadline:
            for key, _ in waiting.select(max(0, deadline - time.monotonic())):
                codes[key.data].add(key.fileobj.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR))
                waiting.unregister(key.fileobj)
                key.fileobj.close()
        for key in waiting.get_map().values():  # no contestaron a tiempo
            codes[key.data].add(None)
            key.fileobj.close()
    return {port: is_open(answers) for port, answers in codes.items()}


def main(arguments: List[str]) -> int:
    if not arguments or not all(re.fullmatch("[0-9]{1,5}", argument) for argument in arguments):
        print(__doc__[__doc__.index("Uso:"):], end="", file=sys.stderr)
        return 2
    signal.alarm(MAX_SECONDS)  # lo corta el sistema: la vigilancia espera a este programa sin límite
    said = sys.stdin.read()
    in_use = [port for port in map(int, arguments) if not is_free(port)]
    if not in_use:
        return 0
    if not addresses(said):  # siempre está por lo menos 127.0.0.1: ifconfig falló
        return NOT_UNDERSTOOD
    outside = network_addresses(said)
    if not outside:
        return NO_NETWORK
    ports = call(outside, in_use)
    for port, answer in ports.items():
        if answer:
            print(port)
    return NO_ANSWER if None in ports.values() else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
