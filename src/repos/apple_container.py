"""El adaptador de Apple `container`: una microVM por análisis, sin carpetas de la Mac.

Apple `container` (macOS 26 o posterior, chip de Apple) crea una VM por contenedor. Cada análisis
tiene su red propia (`container network create --internal`, solo host) y su contenedor. La red se
cierra con un cortafuegos `nft` dentro de la VM, fuera del alcance del usuario del proyecto: la
regla deja pasar solo el puerto del proxy por el gateway de la red, y nada más.

Igual que Colima, el adaptador tiene un registro en disco con el token de cada máquina. Al crear,
se escribe el registro antes de crear la VM y se pone el token como etiqueta del contenedor; si se
interrumpe, el siguiente `create` reclama las suyas. `inspect` acredita el nombre, el registro y la
etiqueta del contenedor, no solo el prefijo.
"""
import json
import os
import re
import shutil
import subprocess
from typing import NamedTuple, Protocol, Tuple

from checkout import Transport
from engine import Capabilities, Machine, Ownership, Proof, Receipt, Unusable
from guest.isolation import Probes, verify_isolation
from image import Image
from protocol import Run

MIN_VERSION = "1.8.0"              # la mínima probada (2026-12-28)
NAME_PREFIX = "mac-code-guard"     # el nombre del contenedor y de su red
READ_MEMORY_GB = 2                 # §6.5: la lectura
INSTALL_MEMORY_GB = 4              # §6.5: la instalación, sin pasar de un cuarto de la Mac
DISK_GB = 10                        # el disco de la VM
LABEL = "mac-code-guard"           # la etiqueta del contenedor, con el token del guard
PROFILE = re.compile(re.escape(NAME_PREFIX) + r"-[0-9a-f]{32}")  # la forma exacta de un nombre del guard

# La orden con la que se crea la VM: red propia (solo host), sin carpetas, sin agente de ssh, sin
# privilegios para el código del proyecto. NET_ADMIN lo usa solo root de la VM para el cortafuegos.
CREATE_FLAGS = (
    "--cpus", "2",
    "--cap-add", "NET_ADMIN",
    "--user", "1000:1000",
    "--read-only",
    "--tmpfs", "/tmp",
)


class Resources(NamedTuple):
    memory_mb: int        # memoria libre de la Mac
    disk_gb: int          # disco libre de la Mac
    total_memory_mb: int  # memoria total de la Mac


class Backend(Protocol):
    """Lo que Apple `container` hace de verdad, detrás del contrato. En las pruebas, un doble en memoria."""

    def version(self) -> str: ...
    def resources(self) -> Resources: ...
    def create(self, name: str, command: Tuple[str, ...], image: Image, token: str) -> Machine: ...
    def apply_firewall(self, machine: Machine) -> bool: ...
    def probe(self, machine: Machine) -> Probes: ...
    def transport(self, machine: Machine) -> Transport: ...
    def stop(self, machine: Machine) -> None: ...
    def destroy(self, machine: Machine, with_data: bool) -> Receipt: ...
    def data_absent(self, machine: Machine) -> bool: ...
    def exists(self, machine: Machine) -> bool: ...
    def label(self, machine: Machine) -> str: ...


_VERSIONS = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")


def _comparable(version):
    """Los tres primeros números de la versión, o None si no se puede fijar."""
    if type(version) is not str:
        return None
    match = _VERSIONS.search(version)
    if not match:
        return None
    return tuple(int(piece) for piece in match.groups())


def network_name(machine_id: str) -> str:
    return machine_id + "-net"


def run_command(machine_id: str, memory_gb: int) -> Tuple[str, ...]:
    """Los argumentos de `container run` para esta VM, sin la imagen ni el proceso."""
    return (
        "--name", machine_id,
        "--network", network_name(machine_id),
        "--memory", f"{memory_gb}g",
        *CREATE_FLAGS,
    )


def _enough(resources, memory_gb):
    """La Mac alcanza para la fase: memoria y disco libres, y la instalación no pasa de un cuarto."""
    if not isinstance(resources, Resources):
        return False
    if resources.memory_mb < memory_gb * 1024 or resources.disk_gb < DISK_GB:
        return False
    if memory_gb == INSTALL_MEMORY_GB and memory_gb * 1024 > resources.total_memory_mb // 4:
        return False
    return True


class AppleContainer:
    """Adaptador de Apple `container` para el contrato `Engine`."""

    def __init__(self, backend: Backend, registry: str):
        self._backend = backend
        self._registry = registry

    # --- el contrato Engine ---

    def probe(self) -> Capabilities:
        version = self._backend.version()
        if _comparable(version) is None or _comparable(version) < _comparable(MIN_VERSION):
            raise Unusable("Apple container no está disponible en una versión suficiente.")
        return Capabilities(True)

    def create(self, run: Run, image: Image) -> Machine:
        if not isinstance(run, Run) or not isinstance(image, Image):
            raise ValueError
        for machine_id in list(self._registered()):
            self._reclaim(machine_id)
        memory_gb = INSTALL_MEMORY_GB if "install_bytes" in run.budgets else READ_MEMORY_GB
        if not _enough(self._backend.resources(), memory_gb):
            raise Unusable("No hay recursos suficientes para el sandbox.")
        machine_id = NAME_PREFIX + "-" + run.id
        token = os.urandom(16).hex()
        self._register(machine_id, token)
        try:
            machine = self._backend.create(machine_id, run_command(machine_id, memory_gb), image, token)
        except Exception:
            self._unregister(machine_id)
            raise
        if not isinstance(machine, Machine):
            self._unregister(machine_id)
            raise ValueError
        return machine

    def isolate(self, machine: Machine, gateway) -> Proof:
        if not isinstance(machine, Machine) or machine.id not in self._registered():
            return Proof(False)
        if self._backend.apply_firewall(machine) is not True:
            return Proof(False)
        proof = verify_isolation(machine, gateway, probe=self._backend.probe)
        return proof if isinstance(proof, Proof) else Proof(False)

    def transport(self, machine: Machine) -> Transport:
        return self._backend.transport(machine)

    def cancel(self, machine: Machine) -> None:
        self._backend.stop(machine)

    def destroy(self, machine: Machine) -> Receipt:
        if not isinstance(machine, Machine):
            return Receipt(False)
        receipt = self._backend.destroy(machine, with_data=True)
        if not isinstance(receipt, Receipt) or receipt.destroyed is not True:
            return Receipt(False)
        if self._backend.data_absent(machine) is not True:
            return Receipt(False)
        self._unregister(machine.id)
        return Receipt(True)

    def inspect(self, machine_id: str) -> Ownership:
        """Acredita nombre, registro y etiqueta antes de retirar."""
        if type(machine_id) is not str or PROFILE.fullmatch(machine_id) is None:
            return Ownership(False)
        token = self._token(machine_id)
        if token is None:
            return Ownership(False)
        if self._backend.label(Machine(machine_id)) != token:
            return Ownership(False)
        return Ownership(True, machine_id)

    # --- el registro propio ---

    def _entry(self, machine_id: str) -> str:
        return os.path.join(self._registry, machine_id)

    def _registered(self) -> Tuple[str, ...]:
        try:
            names = os.listdir(self._registry)
        except OSError:
            return ()
        return tuple(name for name in names if PROFILE.fullmatch(name) is not None)

    def _register(self, machine_id: str, token: str) -> None:
        os.makedirs(self._registry, exist_ok=True)
        tmp = self._entry(machine_id) + ".tmp"
        with open(tmp, "w") as stream:
            stream.write(token)
        os.replace(tmp, self._entry(machine_id))

    def _unregister(self, machine_id: str) -> None:
        try:
            os.unlink(self._entry(machine_id))
        except OSError:
            pass

    def _token(self, machine_id: str):
        try:
            with open(self._entry(machine_id)) as stream:
                return stream.read()
        except OSError:
            return None

    def _reclaim(self, machine_id: str) -> None:
        machine = Machine(machine_id)
        if not self._backend.exists(machine):
            self._unregister(machine_id)
            return
        receipt = self._backend.destroy(machine, with_data=True)
        if not isinstance(receipt, Receipt) or receipt.destroyed is not True:
            raise Unusable("Quedó una máquina de un análisis anterior que no se pudo retirar.")
        self._unregister(machine_id)


# --- El CLI: lo que Apple container hace de verdad ---

# El proceso que mantiene la VM viva mientras el guard trabaja con `container exec`.
INIT = ("sleep", "infinity")


def _run(words, timeout=120.0, input=None):
    """Corre una orden y devuelve (código, salida, errores). Sin excepciones: el CLI puede no estar."""
    try:
        done = subprocess.run(
            words, input=input, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return -1, "", ""
    return (
        done.returncode,
        done.stdout.decode("utf-8", "replace"),
        done.stderr.decode("utf-8", "replace"))


def _memory_mb():
    """(libre, total) en MB. Libre es free + inactive + speculative de vm_stat."""
    total = 0
    code, out, _ = _run(["sysctl", "-n", "hw.memsize"], timeout=10)
    if code == 0:
        try:
            total = int(out.strip()) // (1024 * 1024)
        except ValueError:
            total = 0
    free = 0
    code, out, _ = _run(["vm_stat"], timeout=10)
    if code == 0:
        page = 16384
        match = re.search(r"page size of (\d+) bytes", out)
        if match:
            page = int(match.group(1))
        counts = {}
        for line in out.splitlines():
            found = re.match(r"(Pages [a-z ]+):\s+(\d+)\.", line.strip())
            if found:
                counts[found.group(1)] = int(found.group(2))
        pages = (counts.get("Pages free", 0) + counts.get("Pages inactive", 0)
                 + counts.get("Pages speculative", 0))
        free = pages * page // (1024 * 1024)
    return free, total


def _disk_gb():
    try:
        stats = os.statvfs(os.path.expanduser("~"))
        return int(stats.f_bavail * stats.f_frsize // 1_000_000_000)
    except OSError:
        return 0


def firewall_rules(gateway: str, port: int) -> str:
    """La regla `nft` de la VM: todo cerrado salvo el proxy, por el gateway de la red."""
    return (
        "table inet mcg\n"
        "delete table inet mcg\n"
        "table inet mcg {\n"
        "  chain out {\n"
        "    type filter hook output priority 0; policy drop;\n"
        "    ct state established,related accept\n"
        '    oifname "lo" accept\n'
        f"    ip daddr {gateway} tcp dport {port} accept\n"
        "  }\n"
        "}\n")


class CLI:
    """El `Backend` de verdad: las órdenes de Apple `container` por su CLI.

    `reference` es la imagen ya cargada (por ejemplo, la que se armó con `container build -t`).
    `proxy_port` es el puerto del proxy del guard en la Mac: el único que el cortafuegos deja pasar.
    """

    def __init__(self, reference: str, container: str = "", proxy_port: int = 0):
        self._container = container or shutil.which("container") or "/usr/local/bin/container"
        self._reference = reference
        self._proxy_port = proxy_port

    def _cli(self, *args, timeout=120.0, input=None):
        return _run([self._container, *args], timeout=timeout, input=input)

    def _inspect(self, name):
        code, out, _ = self._cli("inspect", name, timeout=30)
        if code != 0:
            return None
        try:
            rows = json.loads(out)
        except ValueError:
            return None
        if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
            return None
        return rows[0]

    def _gateway(self, name):
        info = self._inspect(name)
        if not info:
            return None
        status = info.get("status")
        networks = status.get("networks") if isinstance(status, dict) else None
        if not isinstance(networks, list) or not networks or not isinstance(networks[0], dict):
            return None
        gateway = networks[0].get("ipv4Gateway")
        return gateway if isinstance(gateway, str) and gateway else None

    def version(self):
        code, out, _ = self._cli("system", "version", "--format", "json", timeout=30)
        if code != 0:
            return ""
        try:
            rows = json.loads(out)
        except ValueError:
            return ""
        for row in rows if isinstance(rows, list) else ():
            if isinstance(row, dict) and row.get("appName") == "container" and isinstance(row.get("version"), str):
                return row["version"]
        return ""

    def resources(self):
        free, total = _memory_mb()
        return Resources(free, _disk_gb(), total)

    def create(self, name, command, image, token):
        network = network_name(name)
        code, _, _ = self._cli("network", "create", "--internal", network)
        if code != 0:
            raise Unusable("No se pudo crear la red del sandbox.")
        code, _, _ = self._cli(
            "run", "-d", *command, "--label", f"{LABEL}={token}", self._reference, *INIT, timeout=180)
        if code != 0:
            self._cli("network", "delete", network)
            raise Unusable("No se pudo crear la máquina del sandbox.")
        return Machine(name)

    def apply_firewall(self, machine):
        if self._proxy_port <= 0:
            return False
        gateway = self._gateway(machine.id)
        if gateway is None:
            return False
        rules = firewall_rules(gateway, self._proxy_port).encode()
        code, _, _ = self._cli(
            "exec", "--user", "0", "-i", machine.id, "nft", "-f", "-", input=rules, timeout=60)
        return code == 0

    def probe(self, machine):
        raise NotImplementedError("faltan las doce pruebas del aislamiento")

    def transport(self, machine):
        raise NotImplementedError("falta el transporte del invitado")

    def stop(self, machine):
        code, _, _ = self._cli("stop", "--time", "1", machine.id, timeout=60)
        if code != 0:
            self._cli("kill", machine.id, timeout=30)

    def destroy(self, machine, with_data):
        code, _, _ = self._cli("rm", "--force", machine.id, timeout=120)
        network_code, _, _ = self._cli("network", "delete", network_name(machine.id), timeout=60)
        return Receipt(code == 0 and network_code == 0)

    def data_absent(self, machine):
        if self.exists(machine):
            return False
        code, _, _ = self._cli("network", "inspect", network_name(machine.id), timeout=30)
        return code != 0

    def exists(self, machine):
        return self._inspect(machine.id) is not None

    def label(self, machine):
        info = self._inspect(machine.id)
        if not info:
            return ""
        configuration = info.get("configuration")
        labels = configuration.get("labels") if isinstance(configuration, dict) else None
        if not isinstance(labels, dict):
            return ""
        value = labels.get(LABEL)
        return value if isinstance(value, str) else ""
