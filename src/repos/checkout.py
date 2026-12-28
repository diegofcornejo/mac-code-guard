"""La Mac fija una rama y su objeto. Solo el invitado materializa el árbol."""
import re
import time
from tempfile import TemporaryDirectory
from typing import BinaryIO, Callable, Iterable, NamedTuple, Optional, Protocol, Tuple

from address import Address, MAX_ADDRESS, SITES, TWO_PARTS, pick_branch, understand
from egress import Endpoint, public_ip, target
from guest.checkout import Guest, Policy, materialize
from protocol import Run
from proxy import GB

Consent = Callable[[str], bool]


class CheckoutError(Exception):
    """No se entrega el texto de un error de git, que puede contener secretos."""


class AccessRequired(Exception):
    """Solo un desafío de autenticación verificado al pedir las referencias públicas."""


class _Moved(Exception):
    """El servidor devolvió una punta distinta."""


class Refs(NamedTuple):
    default: str  # destino simbólico de HEAD, sin refs/heads/
    heads: Iterable[Tuple[str, str]]


class Revision(NamedTuple):
    branch: str
    commit: str
    missing: Tuple[str, ...] = ()


class Route(NamedTuple):
    url: str
    endpoint: Endpoint
    private: bool
    redirects: bool = False


class SSHProof(NamedTuple):
    run_id: str
    url: str
    endpoint: Endpoint
    verified_host: str
    forwarding: bool
    redirects: bool
    inherited_config: bool
    host_only: bool
    isolated_credentials: bool


class Transport(Guest, Protocol):
    """Adaptador de confianza en la Mac, exclusivo de Run. No hay transporte por defecto.

    Cada operación respeta plazo y cancelación incluso al bloquearse. Antes de reenviar
    cada bloque de red se descuenta del saldo compartido read_bytes (una sola vez).
    Sin entorno heredado, plantillas, ayudantes ni protocolos alternativos. Solo refs
    y download privados pueden usar la autorización de la Mac para la URL exacta.
    """
    def isolated_guest(self, run: Run) -> bool: ...
    def resolve(self, name: str) -> Iterable[str]: ...

    def pin(self, run: Run, route: Route) -> bool:
        """Antes de pedir datos: IP única sin resolver otra vez, identidad del servidor,
        ruta y protocolo fijos, sin redirecciones, canal aislado y cuotas garantizadas.
        False si no se puede garantizar todo eso hasta terminar la descarga.
        """
        ...

    def pin_ssh(self, run: Run, route: Route) -> SSHProof:
        """Solo en la Mac y sin autenticar al usuario. Acreditar el servidor por su
        nombre original sobre la IP fijada. Mantener ese canal para refs y download,
        sin nueva resolución, saltos ni reenvíos (incluido el agente). No usar la VM.
        """
        ...

    def refs(self, route: Route, directory: Optional[str]) -> Refs: ...

    def download(self, route: Route, directory: Optional[str], ref: str, policy: Policy) -> str:
        """Solo esa referencia. En la VM si directory es None; devolver el objeto obtenido."""
        ...

    def pack_tip(self, directory: str, commit: str) -> BinaryIO:
        """PACK autónomo de ese commit y su árbol, sin padres, otras refs ni metadatos locales."""
        ...

    def import_stdin(self, blocks: Iterable[bytes]) -> str:
        """Enviar solo los bytes por stdin. Importar en la VM y devolver la punta fijada."""
        ...


def _validate(address):
    if type(address) is not Address or type(address.is_ssh) is not bool:
        raise ValueError
    url = address.ssh if address.is_ssh else address.https
    if address.rest:
        url += ("/tree/" if address.host in TWO_PARTS else "/-/tree/") + address.rest
    if understand(url) != address:
        raise ValueError


def select(address: Address, refs: Refs) -> Revision:
    try:
        _validate(address)
        heads = {}
        remaining = 4 * 1024 * 1024
        for name, oid in refs.heads:
            remaining -= len(name) + len(oid)
            if remaining < 0 or len(heads) >= 50_000 or name in heads or len(name) > MAX_ADDRESS:
                raise ValueError
            if not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", oid) or not oid.strip("0"):
                raise ValueError
            heads[name] = oid
        branch = pick_branch(address.rest, heads)[0] if address.rest else refs.default
        if not address.rest:
            pick_branch(branch, (branch,))
        if branch.endswith(".") or any(p.startswith(".") or p.endswith(".lock") for p in branch.split("/")):
            raise ValueError
        return Revision(branch, heads[branch])
    except Exception:
        raise CheckoutError("No se pudo identificar la rama. Copia la dirección de la página principal.") from None


def _transfer(run, transport, directory, commit, limit):
    complete = False

    def blocks():
        nonlocal complete
        remaining = limit - 4
        yield commit.encode("ascii") + b"\n"
        _check(run)
        yield b"PACK"
        while True:
            _check(run)
            size = min(65536, remaining + 1)
            block = stream.read(size)
            _check(run)
            if type(block) is not bytes or len(block) > min(size, remaining):
                raise ValueError
            if not block:
                complete = remaining < limit - 4
                return
            remaining -= len(block)
            yield block

    with transport.pack_tip(directory, commit) as stream:
        _check(run)
        # Solo un descarte temprano de formatos ajenos. La VM comprueba el paquete entero.
        if limit <= 4 or stream.read(4) != b"PACK":
            raise ValueError
        _check(run)
        if transport.import_stdin(blocks()) != commit or not complete:
            raise ValueError


def _check(run):
    balance = run.budgets["read_bytes"]
    if (run.cancelled() or not time.monotonic() < run.deadline
            or type(balance) is not int or not 0 <= balance <= GB):
        raise ValueError
    return balance


def _private_ssh(run, address, transport):
    endpoint = Endpoint(public_ip(address.host, transport.resolve), 22)
    route = Route(address.ssh, endpoint, True)
    if not _check(run):
        raise ValueError
    proof = transport.pin_ssh(run, route)
    if (type(proof) is not SSHProof or proof.run_id != run.id or proof.url != route.url
            or type(proof.endpoint) is not Endpoint or proof.endpoint != endpoint
            or proof.verified_host != address.host or proof.forwarding is not False
            or proof.redirects is not False or proof.inherited_config is not False
            or proof.host_only is not True or proof.isolated_credentials is not True):
        raise ValueError
    return route


def _download(run, address, transport, directory):
    private = directory is not None
    if not _check(run):
        raise ValueError
    if private and address.is_ssh:
        route = _private_ssh(run, address, transport)
    else:
        route = Route(address.https, target(address.host, 443, transport.resolve), private)
        if not _check(run) or transport.pin(run, route) is not True:
            raise ValueError
    if not _check(run):
        raise ValueError
    try:
        refs = transport.refs(route, directory)
    except AccessRequired:
        if private:
            raise ValueError
        return None
    revision = select(address, refs)
    limit = _check(run)
    if not limit:
        raise ValueError
    actual = transport.download(route, directory, "refs/heads/" + revision.branch, Policy())
    _check(run)
    if actual != revision.commit:
        raise _Moved
    if private:
        _transfer(run, transport, directory, actual, limit)
    return revision


def fetch(run: Run, address: Address, transport: Transport, consent: Consent = lambda url: False) -> Revision:
    try:
        _validate(address)
        if not _check(run) or transport.isolated_guest(run) is not True:
            raise ValueError
        revision = None
        if not address.is_ssh or address.host in SITES:
            revision = _download(run, address, transport, None)
        if revision is None:
            if not _check(run) or consent(address.ssh if address.is_ssh else address.https) is not True:
                raise ValueError
            with TemporaryDirectory() as directory:
                revision = _download(run, address, transport, directory)
        skipped = materialize(transport, revision.commit, lambda: _check(run))
        _check(run)
        missing = []
        if skipped.submodules:
            missing.append("No se revisaron los submódulos.")
        if skipped.lfs:
            missing.append("No se revisaron los archivos de Git LFS.")
        return revision._replace(missing=tuple(missing))
    except _Moved:
        raise CheckoutError("La rama cambió durante la descarga. Vuelve a analizar el repositorio.") from None
    except Exception:
        raise CheckoutError("No se pudo descargar el repositorio. Copia la dirección de la página principal.") from None
