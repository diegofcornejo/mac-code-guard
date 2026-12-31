"""Destinos de la VM. No se vuelve a resolver el nombre para conectar."""
import re
from ipaddress import ip_address
from typing import Callable, Iterable, NamedTuple

Resolver = Callable[[str], Iterable[str]]


class Endpoint(NamedTuple):
    ip: str
    port: int


class NonPublic(ValueError):
    """Intento de llegar a una red no pública, distinto de un fallo de resolución."""


class Unresolved(ValueError):
    """La resolución no devolvió direcciones o falló el sistema: es un error esperable de red."""


# Bloques especiales de IANA, incluidos los de transición y documentación.
# Se excluyen también las excepciones públicas dentro de un bloque especial.
SPECIAL4 = (
    ("0.0.0.0", 8), ("10.0.0.0", 8), ("100.64.0.0", 10), ("127.0.0.0", 8),
    ("169.254.0.0", 16), ("172.16.0.0", 12), ("192.0.0.0", 24), ("192.0.2.0", 24),
    ("192.31.196.0", 24), ("192.52.193.0", 24), ("192.88.99.0", 24), ("192.168.0.0", 16),
    ("192.175.48.0", 24), ("198.18.0.0", 15), ("198.51.100.0", 24), ("203.0.113.0", 24),
    ("224.0.0.0", 3),
)
SPECIAL6 = (
    ("2001::", 23), ("2001:db8::", 32), ("2002::", 16), ("2620:4f:8000::", 48), ("3fff::", 20),
)


def _public(text: str) -> str:
    if type(text) is not str or not 1 <= len(text) <= 39:
        raise ValueError
    if "%" in text:
        raise NonPublic
    address = ip_address(text)
    value = int(address)
    bits, blocks = 32, SPECIAL4
    if ":" in text:
        # Solo unicast global 2000::/3, sin notación mixta ni ISATAP.
        if value >> 125 != 1 or "." in text or ((value >> 32) & 0xffffffff) in (0x5efe, 0x02005efe):
            raise NonPublic
        bits, blocks = 128, SPECIAL6
    elif str(address) != text:
        raise ValueError
    for base, prefix in blocks:
        if (value ^ int(ip_address(base))) >> (bits - prefix) == 0:
            raise NonPublic
    return str(address)


def host_name(host: str) -> str:
    if type(host) is not str or not 1 <= len(host) <= 253 or not host.isascii() or "%" in host:
        raise ValueError
    host = host.lower()
    if ":" in host or re.fullmatch(r"[0-9.]+", host):
        canonical = str(ip_address(host))
        if "." in host and (":" in host or canonical != host):
            raise ValueError
        return canonical
    labels = host.split(".")
    if len(labels) < 2 or not re.fullmatch(r"[a-z][a-z0-9-]*", labels[-1]):
        raise ValueError
    if not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels):
        raise ValueError
    return host


def target(host: str, port: int, resolve: Resolver) -> Endpoint:
    if type(port) is not int or port not in (80, 443):
        raise ValueError
    return Endpoint(public_ip(host, resolve), port)


def public_ip(host: str, resolve: Resolver) -> str:
    """Valida el conjunto entero y fija una IP. No da permiso para usar ningún puerto."""
    name = host_name(host)
    if ":" in name or re.fullmatch(r"[0-9.]+", name):
        return _public(name)
    if name.endswith((".localhost", ".local", ".localdomain", ".internal", ".lan", ".home", ".arpa", ".onion")):
        raise NonPublic
    first = ""
    try:
        answers = resolve(name)
        for index, answer in enumerate(answers):
            if index >= 64:
                raise ValueError
            ip = _public(answer)
            if not first:
                first = ip
    except OSError:
        raise Unresolved from None
    if not first:
        raise Unresolved
    return first
