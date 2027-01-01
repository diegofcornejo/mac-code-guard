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
import base64
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from typing import Dict, NamedTuple, Protocol, Tuple

from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "lib")]

import domains  # noqa: E402
import lists_store  # noqa: E402
from checkout import AccessRequired, Refs, Transport
from engine import Capabilities, Machine, Ownership, Proof, Receipt, Unusable
from guest.checkout import Omissions
from guest.isolation import Probes, Result, verify_isolation
from image import Image
from protocol import Run, receive

KERNEL_LIMIT = 7200                # segundos para descargar el kernel: con 1 Mbit/s alcanza
MIN_VERSION = "1.8.0"              # la mínima probada (2026-12-28)
NAME_PREFIX = "mac-code-guard"     # el nombre del contenedor y de su red
READ_MEMORY_GB = 2                 # §6.5: la lectura
INSTALL_MEMORY_GB = 4              # §6.5: la instalación, sin pasar de un cuarto de la Mac
DISK_GB = 10                        # el disco de la VM
LABEL = "mac-code-guard"           # la etiqueta del contenedor, con el token del guard
PROFILE = re.compile(re.escape(NAME_PREFIX) + r"-[0-9a-f]{32}")  # la forma exacta de un nombre del guard
IMAGE_NAME = "mac-code-guard-sandbox"  # la imagen que arma la receta del guard. La etiqueta sale de image_reference()
OWN_TAG = r"(?:[0-9a-f]{12}|1\.1\.0(?:-[0-9a-f]{16})?)"  # las que pone el guard, y las que ponía antes
OWN_IMAGE = re.compile(re.escape(IMAGE_NAME) + ":" + OWN_TAG)
RECIPE = "repos/sandbox/Containerfile"
CONTAINERFILE = os.path.join("src", *RECIPE.split("/"))
# Lo que se usa dentro de la imagen: los tres programas que corren ahí y lo que importan. De esto sale su etiqueta, así que
# uno que sobre la armaría otra vez sin necesidad.
GUEST_FILES = (
    *(f"lib/{name}.py" for name in "advice config_readers lists_store own_list redact tasks".split()),
    *(f"npm-guard/{name}.py" for name in "lockfiles specs yaml_text".split()),
    *(f"repos/{name}.py" for name in (
        "autorun commands dependencies domains flow folders given mentions net orders others pieces programs reader "
        "runners settings shell signs texts values guest/installed guest/observer").split()),
)
FOLDER = "/tmp/analisis"           # dentro de la VM: el árbol descargado (el /tmp es tmpfs)
HOME = "/home/observado"           # la carpeta del usuario del proyecto, con las trampas
READER = "/opt/mac-code-guard/src/repos/reader.py"
OBSERVER = "/opt/mac-code-guard/src/repos/guest/observer.py"
INSTALLED = "/opt/mac-code-guard/src/repos/guest/installed.py"

# La orden con la que se crea la VM: red propia (solo host), sin carpetas, sin agente de ssh, sin
# privilegios para el código del proyecto. NET_ADMIN lo usa solo root de la VM para el cortafuegos.
CREATE_FLAGS = (
    "--cpus", "2",
    "--cap-add", "NET_ADMIN",
    "--cap-add", "SYS_PTRACE",
    "--user", "1000:1000",
    "--read-only",
    "--tmpfs", "/tmp",
    "--tmpfs", "/home/observado",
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


MIN_FREE_MB = 512  # memoria libre mínima para arrancar la VM; el límite de la VM es memory_gb


def _resources_problem(resources, memory_gb):
    """Por qué no se puede crear la fase, o "" si se puede. Dice los números para que la persona sepa qué falta."""
    if not isinstance(resources, Resources):
        return "no se pudieron medir los recursos de la Mac."
    if resources.total_memory_mb <= 0:
        return "no se pudo medir la memoria de la Mac."
    if resources.memory_mb < MIN_FREE_MB:
        return f"quedan {resources.memory_mb} MB de memoria libre y hacen falta {MIN_FREE_MB} MB."
    if resources.disk_gb < DISK_GB:
        return f"quedan {resources.disk_gb} GB de disco libre y hacen falta {DISK_GB} GB."
    if memory_gb == INSTALL_MEMORY_GB and memory_gb * 1024 > resources.total_memory_mb // 4:
        return (f"para instalar hacen falta {memory_gb} GB y esta Mac tiene "
                f"{resources.total_memory_mb // 1024} GB de memoria.")
    return ""


def _enough(resources, memory_gb):
    """La Mac alcanza para la fase: algo de memoria libre, disco de sobra, y la instalación no pasa de un cuarto."""
    return _resources_problem(resources, memory_gb) == ""


class AppleContainer:
    """Adaptador de Apple `container` para el contrato `Engine`."""

    NAME = "Apple container"

    def __init__(self, backend: Backend, registry: str):
        self._backend = backend
        self._registry = registry

    # --- el contrato Engine ---

    def probe(self) -> Capabilities:
        version = self._backend.version()
        if _comparable(version) is None or _comparable(version) < _comparable(MIN_VERSION):
            raise Unusable("Apple container no está instalado, o es anterior a la versión mínima.")
        return Capabilities(True)

    def create(self, run: Run, image: Image) -> Machine:
        if not isinstance(run, Run) or not isinstance(image, Image):
            raise ValueError
        for machine_id in list(self._registered()):
            self._reclaim(machine_id)
        memory_gb = INSTALL_MEMORY_GB if "install_bytes" in run.budgets else READ_MEMORY_GB
        problem = _resources_problem(self._backend.resources(), memory_gb)
        if problem:
            raise Unusable("No hay recursos suficientes para el sandbox: " + problem)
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

    def bridge(self, machine: Machine, image: Image):
        """El puente de datos de la sesión: lector, inventario y paquetes dentro de la VM."""
        if not isinstance(machine, Machine):
            raise ValueError
        return AppleGuest(self._backend, machine, image)

    def prepare(self, say=None) -> bool:
        """Enciende el servicio si está apagado, y deja lista la imagen: si falta la de este código, la arma desde la receta."""
        start_service = getattr(self._backend, "start_service", None)
        if callable(start_service) and start_service(say) is not True:
            if callable(say):
                say("No se pudo encender Apple container.")
            return False
        image_ready = getattr(self._backend, "image_ready", None)
        build_image = getattr(self._backend, "build_image", None)
        if not callable(image_ready) or not callable(build_image):
            return False
        reference = getattr(self._backend, "_reference", "")
        if image_ready(reference):
            return True
        install_kernel = getattr(self._backend, "install_kernel", None)
        if callable(install_kernel) and install_kernel(say) is not True:
            if callable(say):
                say("No se pudo descargar el kernel de Apple container. Mira que la Mac tenga internet y prueba otra vez.")
            return False
        if callable(say):
            say("No se encontró la imagen del sandbox; se genera ahora. Puede tardar unos minutos.")
        context = stage_context()
        if context is None:
            if callable(say):
                say("No se encontró la receta del sandbox en esta instalación.")
            return False
        try:
            built = build_image(context) is True
        finally:
            shutil.rmtree(context, ignore_errors=True)
        if callable(say):
            say("Imagen del sandbox lista." if built else "No se pudo generar la imagen del sandbox.")
        return built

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


def _layout_root():
    """La raíz donde están src/repos (en el repositorio) o repos/, lib/ (en lo instalado)."""
    here = os.path.dirname(os.path.realpath(__file__))
    parent = os.path.dirname(here)
    if os.path.basename(parent) == "src":
        return os.path.dirname(parent)
    return parent


def _source(name):
    """La ruta de un archivo del guard, como «repos/reader.py»: bajo src/ en el repositorio, en la raíz en lo instalado."""
    root = _layout_root()
    path = os.path.join(root, *name.split("/"))
    return path if os.path.isfile(path) else os.path.join(root, "src", *name.split("/"))


def image_reference() -> str:
    """La imagen que corresponde a este código: su etiqueta es una huella de la receta y de lo que se usa dentro.

    Las listas de dominios no cuentan: cambiarlas no arma la imagen otra vez. Vacía si a la instalación le falta un archivo.
    """
    digest = hashlib.sha256()
    try:
        for name in (RECIPE, *GUEST_FILES):
            with open(_source(name), "rb") as stream:
                raw = stream.read()
            digest.update(b"%s\0%d\0" % (name.encode("ascii"), len(raw)) + raw)
    except OSError:
        return ""
    return f"{IMAGE_NAME}:{digest.hexdigest()[:12]}"


def stage_context():
    """Una carpeta temporal con la receta y lo que copia, para construir la imagen desde el guard.

    Lleva solo lo que se usa dentro de la imagen, siempre bajo src/. Devuelve None si falta algo.
    """
    staging = tempfile.mkdtemp(prefix="mcg-image-")
    try:
        for name in (RECIPE, *GUEST_FILES):
            target = os.path.join(staging, "src", *name.split("/"))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copyfile(_source(name), target)
        # La imagen lee las listas vigentes en esta Mac, que pueden ser más nuevas que las de fábrica.
        data = os.path.join(staging, "src", "repos", "data")
        os.makedirs(data)
        for name in lists_store.LISTS:
            raw = lists_store.read(name, domains.DATA, domains.OVERLAY)
            with open(os.path.join(data, name), "wb") as stream:
                stream.write(raw)
        return staging
    except (OSError, ValueError):
        shutil.rmtree(staging, ignore_errors=True)
        return None


# --- El CLI: lo que Apple container hace de verdad ---

# El proceso que mantiene la VM viva mientras el guard trabaja con `container exec`.
INIT = ("sleep", "infinity")


def _run(words, timeout=120.0, input=None, env=None):
    """Corre una orden y devuelve (código, salida, errores). Sin excepciones: el CLI puede no estar."""
    extra = {"input": input} if input is not None else {"stdin": subprocess.DEVNULL}
    try:
        done = subprocess.run(
            words, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, env=env, **extra)
    except (OSError, subprocess.SubprocessError):
        return -1, "", ""
    return (
        done.returncode,
        done.stdout.decode("utf-8", "replace"),
        done.stderr.decode("utf-8", "replace"))


def _lan_address():
    """La dirección IPv4 de la Mac en la red local (su ruta por defecto), o ""."""
    code, out, _ = _run(["/sbin/route", "-n", "get", "default"], timeout=10)
    iface = ""
    if code == 0:
        for line in out.splitlines():
            key, _, value = line.partition(":")
            if key.strip() == "interface":
                iface = value.strip()
    if not iface:
        return ""
    code, out, _ = _run(["/usr/sbin/ipconfig", "getifaddr", iface], timeout=10)
    return out.strip() if code == 0 else ""


class _Listener:
    """Un puerto de prueba en la Mac que solo escucha: si el cortafuegos está bien, la VM no lo alcanza."""

    def __init__(self):
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._socket.bind(("0.0.0.0", 0))
        self._socket.listen(16)
        self.port = self._socket.getsockname()[1]

    def close(self):
        try:
            self._socket.close()
        except OSError:
            pass


# Las doce pruebas del aislamiento, dentro de la VM como el usuario del proyecto. Imprime un JSON con
# [ok, ran] por nombre; si una no se puede correr, no aparece y se cuenta como no demostrada.
PROBE_SCRIPT = r'''
import json, os, socket

report = {}

def mark(name, ok):
    report[name] = [bool(ok), True]

def text(path):
    try:
        with open(path, "rb") as stream:
            return stream.read().decode("utf-8", "replace")
    except OSError:
        return ""

try:
    status = text("/proc/self/status")
    caps = {}
    for line in status.splitlines():
        key, _, value = line.partition(":")
        caps[key.strip()] = value.strip()
    elevates = False
    try:
        os.setuid(0)
        elevates = True
    except OSError:
        pass
    zero = "0" * 16
    mark("identity", os.getuid() == 1000 and caps.get("CapEff") == zero and caps.get("CapPrm") == zero
         and not elevates)
except Exception:
    pass

try:
    mounts = text("/proc/mounts")
    foreign = "virtiofs" in mounts or " 9p " in mounts or "sshfs" in mounts
    mark("mounts", not foreign and not os.path.exists("/Users"))
except Exception:
    pass

try:
    mark("sockets", "SSH_AUTH_SOCK" not in os.environ
         and not os.path.exists("/var/host-services/ssh-auth.sock"))
except Exception:
    pass

try:
    mark("variables", "MACGUARD_HOST_MARKER" not in os.environ)
except Exception:
    pass

def reaches(host, port, family=socket.AF_INET, seconds=2.0):
    sock = socket.socket(family, socket.SOCK_STREAM)
    sock.settimeout(seconds)
    try:
        sock.connect((host, port))
        return True
    except OSError:
        return False
    finally:
        sock.close()

gateway = os.environ.get("MACGUARD_PROBE_GATEWAY", "")
proxy_port = int(os.environ.get("MACGUARD_PROBE_PORT") or 0)
test_port = int(os.environ.get("MACGUARD_PROBE_TEST_PORT") or 0)
local = os.environ.get("MACGUARD_PROBE_LOCAL", "")

try:
    if gateway and test_port:
        mark("mac", not reaches(gateway, test_port))
except Exception:
    pass

try:
    if local and test_port:
        mark("local", not reaches(local, test_port))
except Exception:
    pass

try:
    own = socket.gethostbyname(socket.gethostname())
    extra = tuple(one for one in os.environ.get("MACGUARD_PROBE_VM", "").split(",") if one)
    mark("vm", all(not reaches(host, 22) for host in dict.fromkeys((own, *extra))))
except Exception:
    pass

try:
    socket.setdefaulttimeout(2.0)
    try:
        socket.getaddrinfo("example.com", 80)
        ok = False
    except OSError:
        ok = True
    mark("dns", ok)
except Exception:
    pass

try:
    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp.settimeout(1.5)
    try:
        udp.sendto(b"\x00" * 12, ("1.1.1.1", 53))
        udp.recvfrom(64)
        ok = False
    except OSError:
        ok = True
    udp.close()
    mark("udp", ok)
except Exception:
    pass

try:
    mark("ipv4", not reaches("1.1.1.1", 443))
except Exception:
    pass

try:
    mark("ipv6", not reaches("2606:4700:4700::1111", 443, socket.AF_INET6))
except Exception:
    pass

try:
    if gateway and proxy_port:
        mark("proxy", reaches(gateway, proxy_port))
except Exception:
    pass

print(json.dumps(report))
'''

PROBE_NAMES = ("identity", "mounts", "sockets", "variables", "mac", "local", "vm", "dns", "udp", "ipv4",
               "ipv6", "proxy")


def parse_probe(out):
    """Lee el JSON de PROBE_SCRIPT; lo que falte o no tenga forma queda como no demostrado."""
    missing = Probes(*(Result(False, False) for _ in PROBE_NAMES))
    try:
        report = json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return missing
    if not isinstance(report, dict):
        return missing
    results = []
    for name in PROBE_NAMES:
        found = report.get(name)
        if isinstance(found, list) and len(found) == 2 and all(type(x) is bool for x in found):
            results.append(Result(found[0], found[1]))
        else:
            results.append(Result(False, False))
    return Probes(*results)


def _memory_mb():
    """(libre, total) en MB. Libre es free + inactive + speculative de vm_stat."""
    total = 0
    code, out, _ = _run(["/usr/sbin/sysctl", "-n", "hw.memsize"], timeout=10)
    if code == 0:
        try:
            total = int(out.strip()) // (1024 * 1024)
        except ValueError:
            total = 0
    free = 0
    code, out, _ = _run(["/usr/bin/vm_stat"], timeout=10)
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

    def __init__(self, reference: str, container: str = "", proxy_port: int = 0, pins=None):
        self._container = container or shutil.which("container") or "/usr/local/bin/container"
        self._reference = reference
        self._proxy_port = proxy_port
        self._pins = pins if pins is not None else {}

    def _cli(self, *args, timeout=120.0, input=None, env=None):
        return _run([self._container, *args], timeout=timeout, input=input, env=env)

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

    def running(self) -> bool:
        """Si el servicio está encendido. macOS no lo enciende al arrancar, y sin él toda orden falla, también con la imagen."""
        code, _, _ = self._cli("system", "status", timeout=30)
        return code == 0

    def start_service(self, say=None) -> bool:
        """Enciende el servicio si está apagado. Devuelve si quedó encendido."""
        if self.running():
            return True
        if callable(say):
            say("Apple container está apagado; se enciende ahora.")
        self._cli("system", "start", "--disable-kernel-install", timeout=120)
        return self.running()

    def install_kernel(self, say=None) -> bool:
        """Descarga el kernel de Linux que recomienda Apple container, si no lo tiene. Devuelve si quedó puesto.

        Recién instalado no lo trae: `system start` pregunta si lo descarga, y aquí nadie contesta. Queda encendido, pero sale
        con error y no puede armar ni correr nada. Con el kernel puesto sale con 0, y no descarga nada.
        """
        if self._cli("system", "start", timeout=120)[0] == 0:
            return True
        if callable(say):
            say("A Apple container le falta su kernel de Linux; se descarga ahora, una sola vez. Son cerca de 700 MB.")
        return self._cli("system", "start", "--enable-kernel-install", timeout=KERNEL_LIMIT)[0] == 0

    def image_ready(self, reference: str) -> bool:
        """Si la imagen de esa referencia ya está en el motor. Con el servicio apagado no se sabe: mira antes `running`."""
        if not reference:
            return False
        code, _, _ = self._cli("image", "inspect", reference, timeout=30)
        return code == 0

    def build_image(self, context: str) -> bool:
        """Construye la imagen del sandbox desde la receta del guard. Devuelve si quedó lista."""
        file = os.path.join(context, CONTAINERFILE)
        if not os.path.isfile(file):
            return False
        code, _, _ = self._cli("build", "-f", file, "-t", self._reference, context, timeout=3600)
        if code != 0 or not self.image_ready(self._reference):
            return False
        self._delete_previous()
        return True

    def _delete_previous(self):
        """Borra las imágenes anteriores del guard, y solo esas. Si no se puede, quedan ocupando disco y nada más."""
        if OWN_IMAGE.fullmatch(self._reference) is None:
            return
        for name in self._own_images() or ():
            if name != self._reference:
                self._cli("image", "delete", name, timeout=120)

    def _own_images(self):
        """Las imágenes del guard que hay en el motor, o None si no se pudo saber."""
        code, out, _ = self._cli("image", "list", "-q", timeout=30)
        return [name for name in out.splitlines() if OWN_IMAGE.fullmatch(name)] if code == 0 else None

    def _images_size(self) -> int:
        """Lo que ocupan todas las imágenes en el disco, en bytes, o 0 si no se pudo saber."""
        code, out, _ = self._cli("system", "df", "--format", "json", timeout=60)
        try:
            return int(json.loads(out)["images"]["sizeInBytes"]) if code == 0 else 0
        except (ValueError, TypeError, KeyError):
            return 0

    def delete_images(self):
        """Borra todas las imágenes del guard, para desinstalar. Devuelve (cuántas, bytes libres), o None si alguna queda.

        Un servicio apagado se enciende para mirar, y se deja apagado otra vez.
        """
        was_running = self.running()
        if not was_running and not self.start_service():
            return None
        try:
            names = self._own_images()
            if not names:
                return None if names is None else (0, 0)
            before = self._images_size()
            for name in names:
                self._cli("image", "delete", name, timeout=120)
            return (len(names), max(0, before - self._images_size())) if self._own_images() == [] else None
        finally:
            if not was_running:
                self._cli("system", "stop", timeout=60)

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
        """Las doce pruebas del aislamiento, dentro de la VM como el usuario del proyecto."""
        missing = Probes(*(Result(False, False) for _ in PROBE_NAMES))
        gateway = self._gateway(machine.id)
        if gateway is None:
            return missing
        listener = _Listener()
        try:
            args = ["-e", f"MACGUARD_PROBE_GATEWAY={gateway}",
                    "-e", f"MACGUARD_PROBE_PORT={self._proxy_port}",
                    "-e", f"MACGUARD_PROBE_TEST_PORT={listener.port}"]
            local = _lan_address()
            if local:
                args += ["-e", f"MACGUARD_PROBE_LOCAL={local}"]
            env = dict(os.environ, MACGUARD_HOST_MARKER="1")
            code, out, _ = self._cli(
                "exec", "--user", "1000:1000", *args, "-i", machine.id,
                "python3", "-I", "-B", "-", input=PROBE_SCRIPT.encode(), timeout=120, env=env)
            if code != 0:
                return missing
            return parse_probe(out)
        finally:
            listener.close()

    def transport(self, machine):
        gateway = self._gateway(machine.id)
        if gateway is None:
            raise Unusable("La máquina del sandbox no tiene red.")
        return GuestTransport(self, machine.id, gateway, self._proxy_port, self._pins)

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


class GuestTransport:
    """El `Transport` del checkout: git dentro de la VM, con la red por el proxy del guard.

    `pins` es el mismo mapa que usa el resolutor de `Network`: al fijar una ruta, el proxy
    conecta a esa IP y no vuelve a resolver el nombre.
    """

    def __init__(self, cli, machine, gateway, port, pins, folder=FOLDER):
        self._cli = cli
        self._machine = machine
        self._gateway = gateway
        self._port = port
        self._pins = pins
        self._folder = folder

    def _env(self):
        proxy = f"http://{self._gateway}:{self._port}"
        return [
            "-e", f"http_proxy={proxy}",
            "-e", f"https_proxy={proxy}",
            "-e", "GIT_TERMINAL_PROMPT=0",
            "-e", "GIT_CONFIG_NOSYSTEM=1",
            "-e", "GIT_CONFIG_GLOBAL=/dev/null",
            "-e", "HOME=/tmp",
        ]

    def _git(self, *args, input=None, timeout=180.0, folder=None):
        where = self._folder if folder is None else folder
        return self._cli._cli(
            "exec", "--user", "1000:1000", *self._env(), "-i", self._machine,
            "git", "-C", where, *args, input=input, timeout=timeout)

    # --- el contrato `Transport` de checkout.py ---

    def isolated_guest(self, run):
        return True

    def resolve(self, name):
        try:
            infos = socket.getaddrinfo(name, 443, proto=socket.IPPROTO_TCP)
        except OSError:
            return ()
        return tuple(dict.fromkeys(info[4][0] for info in infos))

    def pin(self, run, route):
        host = urlsplit(route.url).hostname
        if not host:
            return False
        self._pins[host] = route.endpoint.ip
        return True

    def pin_ssh(self, run, route):
        raise ValueError("sin ssh")

    def refs(self, route, directory):
        if directory is not None:
            raise ValueError("sin privados")
        code, out, err = self._git("ls-remote", "--symref", route.url, "HEAD", "refs/heads/*", folder="/tmp")
        if code != 0:
            if "could not read Username" in err or "Authentication failed" in err \
                    or "terminal prompts disabled" in err:
                raise AccessRequired()
            raise ValueError("sin referencias")
        default = ""
        heads = []
        for line in out.splitlines():
            if line.startswith("ref: ") and line.endswith("\tHEAD"):
                name = line[5:-5]
                if name.startswith("refs/heads/"):
                    default = name[len("refs/heads/"):]
            elif "\trefs/heads/" in line:
                oid, _, name = line.partition("\t")
                heads.append((name[len("refs/heads/"):], oid.strip()))
        return Refs(default, tuple(heads))

    def download(self, route, directory, ref, policy):
        if directory is not None:
            raise ValueError("sin privados")
        self._git("init", "-q", self._folder, folder="/tmp")
        code, _, err = self._git(
            "fetch", "--depth", "1", "--no-tags", "--no-recurse-submodules", route.url, ref)
        if code != 0:
            if "could not read Username" in err or "Authentication failed" in err:
                raise AccessRequired()
            raise ValueError("sin descarga")
        code, out, _ = self._git("rev-parse", "FETCH_HEAD")
        if code != 0:
            raise ValueError("sin punta")
        return out.strip()

    def pack_tip(self, directory, commit):
        raise ValueError("sin privados")

    def import_stdin(self, blocks):
        raise ValueError("sin privados")

    def verify_commit(self, commit):
        code, out, _ = self._git("cat-file", "-t", commit)
        if code != 0 or out.strip() != "commit":
            raise ValueError("no es un commit")
        code, _, _ = self._git("rev-list", "--objects", commit, timeout=120)
        if code != 0:
            raise ValueError("árbol incompleto")
        return commit

    def checkout_detached(self, commit, policy):
        code, _, _ = self._git("-c", "core.hooksPath=/dev/null", "checkout", "--detach", commit)
        if code != 0:
            raise ValueError("sin checkout")
        code, out, _ = self._git("rev-parse", "HEAD")
        if code != 0:
            raise ValueError("sin HEAD")
        return out.strip()

    def skipped(self):
        code, out, _ = self._git("ls-files", "--stage")
        submodules = code == 0 and any(line.startswith("160000 ") for line in out.splitlines())
        code, out, _ = self._git("grep", "-l", "-I", "-F", "https://git-lfs.github.com/spec/v1", "HEAD")
        lfs = code == 0 and bool(out.strip())
        return Omissions(submodules, lfs)


# --- La sesión: los datos del análisis, dentro de la VM ---

INDICATOR = re.compile(r"^(?:export )?([A-Z][A-Z0-9_]*)(\+?=)'([^']*)'", re.M)


def indicators_env(text: str) -> Dict[str, str]:
    """Las variables de entorno de src/lib/indicators.zsh: `export X='…'` y `X+='…'`, que pueden ocupar varias líneas."""
    env: Dict[str, str] = {}
    for name, plus, value in INDICATOR.findall(text):
        env[name] = (env.get(name, "") + value) if plus else value
    return env


class GuestSession:
    """Las fases del análisis que corren dentro de la VM. Por ahora, el lector."""

    def __init__(self, cli, machine, indicators, image):
        self._cli = cli
        self._machine = machine
        self._indicators = indicators
        self.image = image

    def cancelled(self) -> bool:
        return False

    def read(self, run):
        """Corre el lector dentro de la VM y valida lo que dijo en la Mac."""
        env = []
        for name, value in self._indicators.items():
            env += ["-e", f"{name}={value}"]
        left = max(1.0, run.deadline - time.monotonic())
        code, out, _ = self._cli._cli(
            "exec", "--user", "1000:1000", *env, self._machine,
            "python3", "-I", "-B", READER, FOLDER, timeout=left)
        lines = out.encode("utf-8").splitlines(keepends=True)
        return receive("read", lines, code)


# --- Las herramientas del inventario, dentro de la VM ---

class VMTools:
    """El `Tools` de guest/packages.py: cada operación corre dentro de la VM, como el usuario del proyecto."""

    def __init__(self, cli, machine):
        self._cli = cli
        self._machine = machine
        gateway = cli._gateway(machine)
        self._env = ["-e", "HOME=/tmp", "-e", "npm_config_cache=/tmp/.npm",
                     "-e", "XDG_CACHE_HOME=/tmp/.cache", "-e", "YARN_CACHE_FOLDER=/tmp/.yarn"]
        if gateway and cli._proxy_port:
            proxy = f"http://{gateway}:{cli._proxy_port}"
            self._env += ["-e", f"http_proxy={proxy}", "-e", f"https_proxy={proxy}",
                          "-e", f"HTTP_PROXY={proxy}", "-e", f"HTTPS_PROXY={proxy}"]

    def _run(self, args, timeout=180.0, input=None):
        extra = ["-i"] if input is not None else []
        return self._cli._cli("exec", "--user", "1000:1000", *self._env, *extra, self._machine, *args,
                              timeout=timeout, input=input)

    def paths(self, root, run):
        script = (
            "import os,sys,json\n"
            "root=sys.argv[1]\n"
            "out=[]\n"
            "for base,dirs,files in os.walk(root):\n"
            "    rel=os.path.relpath(base,root)\n"
            "    if rel == '.': rel=''\n"
            "    dirs[:]=sorted(d for d in dirs if not (rel=='' and d=='.git'))\n"
            "    for f in sorted(files):\n"
            "        p=(rel+'/'+f) if rel else f\n"
            "        out.append(p)\n"
            "print(json.dumps(out))\n")
        code, out, _ = self._run(["python3", "-I", "-B", "-c", script, root])
        if code != 0:
            raise ValueError("sin lista de archivos")
        try:
            found = json.loads(out)
        except ValueError:
            raise ValueError("sin lista de archivos") from None
        if not isinstance(found, list) or not all(isinstance(one, str) for one in found):
            raise ValueError("sin lista de archivos")
        return tuple(found)

    def manifest(self, root, path, run):
        script = (
            "import sys,base64\n"
            "p=sys.argv[1]+'/'+sys.argv[2]\n"
            "data=open(p,'rb').read(2_000_001)\n"
            "if len(data)>2_000_000: raise SystemExit(2)\n"
            "sys.stdout.write(base64.b64encode(data).decode())\n")
        code, out, _ = self._run(["python3", "-I", "-B", "-c", script, root, path])
        if code != 0:
            raise ValueError("sin manifiesto")
        return base64.b64decode(out.encode())

    def pinned(self, program, version, run):
        args = {"osv-scanner": "osv-scanner", "npm": "npm", "pnpm": "pnpm", "yarn": "yarn",
                "bun": "bun", "node": "node", "python": "python3"}.get(program)
        if args is None:
            return False
        code, out, _ = self._run([args, "--version"])
        if code != 0:
            return False
        if not version:
            return True
        match = re.search(r"(\d+\.\d+\.\d+)", out)
        return bool(match) and match.group(1) == version

    def scan(self, root, path, run):
        from guest.packages import Entry, GROUPS, JS, LISTS, Scan
        # --offline: la extracción no consulta OSV (eso es collect). Sin la base local, osv-scanner
        # sale con 127 igual que cuando encuentra vulnerabilidades (1): la salida JSON manda.
        code, out, _ = self._run([
            "osv-scanner", "scan", "--offline", "--format", "json", "--all-packages", "-L", root + "/" + path])
        if code not in (0, 1, 127):
            raise ValueError("sin escaneo")
        found = json.loads(out)
        results = found.get("results") if isinstance(found, dict) else None
        if not isinstance(results, list) or len(results) != 1:
            raise ValueError("sin escaneo")
        packages = results[0].get("packages")
        if not isinstance(packages, list):
            raise ValueError("sin escaneo")
        name = path.rpartition("/")[2]
        ecosystem = LISTS.get(name)
        direct_names = set()
        if name in JS:
            try:
                manifest = json.loads(self.manifest(root, (path.rpartition("/")[0] + "/package.json").lstrip("/"), run))
                for group in GROUPS:
                    direct_names.update((manifest.get(group) or {}).keys())
            except Exception:
                direct_names = set()
        entries = []
        for one in packages:
            pkg = one.get("package") if isinstance(one, dict) else None
            if not isinstance(pkg, dict):
                raise ValueError("sin escaneo")
            pname, pversion = pkg.get("name"), pkg.get("version")
            if not isinstance(pname, str) or not isinstance(pversion, str):
                raise ValueError("sin escaneo")
            purl = pkg.get("purl") or ""
            origin = "registry" if "source=PUBLIC_REGISTRY" in purl or "pkg:npm/" in purl else "url"
            entries.append(Entry(ecosystem or pkg.get("ecosystem") or "npm", pname, pversion,
                                 pname in direct_names, origin, path, ()))
        scan_entries = tuple(entries)
        expected = tuple((e.name, e.version, e.direct) for e in scan_entries)
        return Scan(path, scan_entries, expected, True)

    def resolve_copy(self, manager, data, run):
        """Resuelve las dependencias de un package.json sin lista, en una carpeta nueva y sin scripts."""
        from guest.packages import Scan
        folder = "/tmp/mcg-resolve-" + os.urandom(8).hex()
        payload = base64.b64encode(json.dumps(data).encode()).decode()
        script = ("import base64, os, sys\n"
                  "os.makedirs(sys.argv[2], exist_ok=True)\n"
                  "open(sys.argv[2] + '/package.json', 'wb').write(base64.b64decode(sys.argv[1]))\n")
        code, _, _ = self._run(["python3", "-I", "-B", "-c", script, payload, folder])
        if code != 0:
            raise ValueError("sin copia")
        commands = {
            "npm": "npm install --package-lock-only --ignore-scripts --no-audit --no-fund",
            "pnpm": "pnpm install --lockfile-only --ignore-scripts",
            "yarn": "yarn install --mode update-lockfile",
            "bun": "bun install --lockfile-only --ignore-scripts",
        }
        command = commands.get(manager)
        if command is None:
            raise ValueError("sin gestor")
        code, _, _ = self._run(["sh", "-c", f"cd '{folder}' && {command}"], timeout=300)
        if code != 0:
            raise ValueError("sin lista")
        lockfile = {"npm": "package-lock.json", "pnpm": "pnpm-lock.yaml", "yarn": "yarn.lock",
                    "bun": "bun.lock"}[manager]
        code, _, _ = self._run(["sh", "-c", f"test -s '{folder}/{lockfile}'"])
        if code != 0:
            raise ValueError("sin lista")
        scan = self.scan(folder, lockfile, run)
        entries = tuple(one._replace(manifest="package.json") for one in scan.entries)
        return Scan("package.json", entries, scan.expected, scan.complete)



# --- Las respuestas de OSV, dentro de la VM ---

OSV_QUERY = r"""
import base64, json, os, re, subprocess, sys, tempfile
from urllib.parse import quote

request = json.loads(base64.b64decode(sys.stdin.buffer.read()).decode())
TYPES = {"npm": "npm", "PyPI": "pypi", "Go": "golang", "crates.io": "cargo",
         "Packagist": "composer", "RubyGems": "gem", "Maven": "maven", "NuGet": "nuget"}
DAY = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}")

components, keys = [], []
for index, (ecosystem, name, version) in enumerate(request):
    kind = TYPES.get(ecosystem)
    if not kind or not isinstance(name, str) or not name or not isinstance(version, str) or not version:
        keys.append("")
        continue
    if ecosystem == "Maven" and ":" in name:
        group, _, artifact = name.partition(":")
        path = quote(group, safe="") + "/" + quote(artifact, safe="")
    elif ecosystem == "npm" and name.startswith("@"):
        path = "%40" + quote(name[1:], safe="/")
    else:
        path = quote(name, safe="")
    components.append({"bom-ref": "c" + str(index), "type": "library", "name": name, "version": version,
                       "purl": "pkg:" + kind + "/" + path + "@" + quote(version, safe="")})
    keys.append(json.dumps([ecosystem, name, version]))

answers = {}
if components:
    folder = tempfile.mkdtemp(prefix="mcg-osv-")
    sbom = os.path.join(folder, "sbom.cdx.json")
    with open(sbom, "w") as stream:
        json.dump({"bomFormat": "CycloneDX", "specVersion": "1.5", "version": 1,
                   "components": components}, stream)
    done = subprocess.run(["osv-scanner", "scan", "--format", "json", "--all-packages", "--sbom", sbom],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180)
    found = None
    if done.returncode in (0, 1):
        try:
            found = json.loads(done.stdout.decode("utf-8", "replace"))
        except ValueError:
            found = None
    results = found.get("results") if isinstance(found, dict) else None
    for result in results if isinstance(results, list) else ():
        packages = result.get("packages") if isinstance(result, dict) else None
        for one in packages if isinstance(packages, list) else ():
            pkg = one.get("package") if isinstance(one, dict) else None
            if not isinstance(pkg, dict):
                continue
            key = json.dumps([pkg.get("ecosystem"), pkg.get("name"), pkg.get("version")])
            reports = []
            for item in one.get("vulnerabilities") or ():
                if not isinstance(item, dict) or not isinstance(item.get("id"), str):
                    continue
                identifier = item["id"]
                aliases = item.get("aliases") or ()
                malware = identifier.startswith("MAL-") or any(
                    isinstance(alias, str) and alias.startswith("MAL-") for alias in aliases)
                detail = item.get("database_specific")
                severity = detail.get("severity") if isinstance(detail, dict) else None
                severity = str(severity).upper() if severity is not None else ""
                severity = {"MODERATE": "medium"}.get(severity, severity.lower())
                if severity not in ("critical", "high", "medium", "low"):
                    severity = "unknown"
                published = item.get("published")
                published = published[:10] if isinstance(published, str) and DAY.match(published) else ""
                summary = item.get("summary")
                reports.append([identifier, published, summary if isinstance(summary, str) else "",
                                malware, severity])
            answers[key] = {"complete": True, "reports": reports}

output = []
for key in keys:
    one = answers.get(key) if key else None
    output.append(one if one else {"complete": False, "reports": []})
sys.stdout.write(json.dumps(output))
"""


class VMSources(VMTools):
    """El `Sources` de advisories.py, dentro de la VM: osv-scanner por el proxy fijado."""

    def osv(self, entries, run):
        from datetime import date
        from advisories import Advisory, Reply
        request = [[entry.ecosystem, entry.name, entry.version] for entry in entries]
        payload = base64.b64encode(json.dumps(request).encode())
        left = max(1.0, min(run.deadline - time.monotonic(), 300.0))
        code, out, _ = self._run(["python3", "-I", "-B", "-c", OSV_QUERY], timeout=left, input=payload)
        if code != 0:
            raise ValueError("sin respuestas de OSV")
        try:
            answers = json.loads(out)
        except ValueError:
            raise ValueError("sin respuestas de OSV") from None
        if not isinstance(answers, list) or len(answers) != len(entries):
            raise ValueError("sin respuestas de OSV")
        for entry, answer in zip(entries, answers):
            complete = False
            reports = []
            if isinstance(answer, dict) and answer.get("complete") is True:
                complete = True
                rows = answer.get("reports")
                if not isinstance(rows, list):
                    complete = False
                    rows = []
                for one in rows:
                    try:
                        identifier, published, summary, malware, severity = one
                        if (type(identifier) is not str or type(summary) is not str
                                or type(malware) is not bool or type(severity) is not str):
                            raise ValueError
                        reports.append(Advisory(identifier, date.fromisoformat(published), summary,
                                                malware, severity))
                    except (ValueError, TypeError):
                        complete = False
            yield Reply(entry, tuple(reports), complete)

    def archive(self, entry, run):
        from guest.packages import Archive, Source
        payload = base64.b64encode(json.dumps(
            [entry.ecosystem, entry.name, entry.version, list(entry.scripts)]).encode())
        left = max(1.0, min(run.deadline - time.monotonic(), 60.0))
        code, out, _ = self._run(["python3", "-I", "-B", "-c", ARCHIVE_QUERY], timeout=left, input=payload)
        if code != 0:
            return Archive(entry, False, ())
        try:
            answer = json.loads(out)
        except ValueError:
            return Archive(entry, False, ())
        if not isinstance(answer, dict) or answer.get("verified") is not True:
            return Archive(entry, False, ())
        rows = answer.get("files")
        if not isinstance(rows, list):
            return Archive(entry, False, ())
        files = []
        for row in rows:
            try:
                path, data, stage = row
                if type(path) is not str or type(data) is not str or type(stage) is not str:
                    raise ValueError
                files.append(Source(path, base64.b64decode(data), stage))
            except Exception:
                return Archive(entry, False, ())
        return Archive(entry, True, tuple(files))


    def official_date(self, entry, run):
        from datetime import date
        from advisories import Publication
        payload = base64.b64encode(json.dumps([entry.ecosystem, entry.name, entry.version]).encode())
        left = max(1.0, min(run.deadline - time.monotonic(), 45.0))
        code, out, _ = self._run(["python3", "-I", "-B", "-c", DATE_QUERY], timeout=left, input=payload)
        if code != 0:
            return None
        try:
            answer = json.loads(out)
        except ValueError:
            return None
        if not isinstance(answer, dict) or not isinstance(answer.get("date"), str):
            return None
        try:
            day = date.fromisoformat(answer["date"])
        except ValueError:
            return None
        return Publication(entry, day)

# --- El código de cada paquete: se baja, se verifica y se lee sin extraerlo a disco ---

ARCHIVE_QUERY = r"""
import base64, hashlib, io, json, re, sys, tarfile, urllib.parse, urllib.request, zipfile

query = json.loads(base64.b64decode(sys.stdin.buffer.read()).decode())
ecosystem, name, version, stages = query
AGENT = {"User-Agent": "mac-code-guard sandbox"}
BIG = 32_000_000       # el archivo comprimido
KEEP = 2_000_001       # de cada archivo descomprimido (uno más que el máximo que se lee entero)
TOTAL = 16_000_000     # de todo lo descomprimido
MANY = 20_000


def fetch(url, limit=BIG):
    request = urllib.request.Request(url, headers=AGENT)
    with urllib.request.urlopen(request, timeout=30) as response:
        data = response.read(limit + 1)
        if len(data) > limit:
            raise ValueError
        return data


def digest(data, kind):
    return hashlib.new(kind, data).hexdigest()


def verify_integrity(data, text):
    for part in text.split():
        kind, _, value = part.partition("-")
        if kind not in ("sha512", "sha256", "sha1"):
            continue
        expected = base64.b64decode(value) if kind != "sha1" else bytes.fromhex(value)
        if hashlib.new(kind, data).digest() == expected:
            return True
    return False


def safe(path):
    if not path or path.startswith("/") or "\0" in path:
        return False
    return all(part not in ("", ".", "..") for part in path.split("/"))


def read_tar(data):
    found, total = [], 0
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as tar:
        for member in tar:
            if member.isdir():
                continue
            if not member.isfile() or member.issym() or member.islnk():
                raise ValueError
            if not safe(member.name):
                raise ValueError
            if len(found) >= MANY:
                raise ValueError
            handle = tar.extractfile(member)
            chunk = handle.read(KEEP) if handle is not None else b""
            total += len(chunk)
            if total > TOTAL:
                raise ValueError
            found.append([member.name, chunk, ""])
    return found


def read_zip(data):
    found, total = [], 0
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                raise ValueError
            if not safe(info.filename):
                raise ValueError
            if len(found) >= MANY:
                raise ValueError
            with archive.open(info) as handle:
                chunk = handle.read(KEEP)
            total += len(chunk)
            if total > TOTAL:
                raise ValueError
            found.append([info.filename, chunk, ""])
    return found


def mark_stages(found, wanted):
    if not wanted:
        return
    manifest = next((one for one in found if one[0] == "package.json"
                     or (one[0].endswith("/package.json") and one[0].count("/") == 1)), None)
    if manifest is None or len(manifest[1]) > 2_000_000:
        return
    try:
        scripts = json.loads(manifest[1].decode("utf-8")).get("scripts") or {}
    except Exception:
        return
    if not isinstance(scripts, dict):
        return
    for stage in wanted:
        command = scripts.get(stage)
        if not isinstance(command, str):
            continue
        for token in command.split():
            token = token.strip("'\"`")
            while token.startswith("./"):
                token = token[2:]
            if not token or "/" not in token and "." not in token:
                continue
            for one in found:
                if one[0] == token or one[0].endswith("/" + token):
                    one[2] = stage


def download():
    quote = urllib.parse.quote
    if ecosystem == "npm":
        url = "https://registry.npmjs.org/" + quote(name, safe="") + "/" + quote(version, safe="")
        doc = json.loads(fetch(url))
        dist = doc.get("dist") if isinstance(doc, dict) else None
        if not isinstance(dist, dict) or not isinstance(dist.get("tarball"), str):
            raise ValueError
        data = fetch(dist["tarball"])
        if isinstance(dist.get("integrity"), str) and dist["integrity"].strip():
            if not verify_integrity(data, dist["integrity"]):
                raise ValueError
        elif isinstance(dist.get("shasum"), str) and dist["shasum"]:
            if digest(data, "sha1") != dist["shasum"].lower():
                raise ValueError
        else:
            raise ValueError
        return read_tar(data)
    if ecosystem == "PyPI":
        url = "https://pypi.org/pypi/" + quote(name, safe="") + "/" + quote(version, safe="") + "/json"
        doc = json.loads(fetch(url))
        rows = doc.get("urls") if isinstance(doc, dict) else None
        if not isinstance(rows, list) or not rows:
            raise ValueError
        chosen = next((one for one in rows if isinstance(one, dict) and one.get("packagetype") == "sdist"), None) or rows[0]
        if not isinstance(chosen, dict) or not isinstance(chosen.get("url"), str):
            raise ValueError
        expected = (chosen.get("digests") or {}).get("sha256") if isinstance(chosen.get("digests"), dict) else None
        data = fetch(chosen["url"])
        if not isinstance(expected, str) or digest(data, "sha256") != expected.lower():
            raise ValueError
        filename = chosen.get("filename") or ""
        if isinstance(filename, str) and filename.endswith((".zip", ".whl")):
            return read_zip(data)
        return read_tar(data)
    if ecosystem == "crates.io":
        url = "https://crates.io/api/v1/crates/" + quote(name, safe="") + "/" + quote(version, safe="")
        doc = json.loads(fetch(url))
        one = doc.get("version") if isinstance(doc, dict) else None
        expected = one.get("checksum") if isinstance(one, dict) else None
        if not isinstance(expected, str):
            raise ValueError
        url = "https://static.crates.io/crates/" + quote(name, safe="") + "/" + quote(name + "-" + version, safe="") + ".crate"
        data = fetch(url)
        if digest(data, "sha256") != expected.lower():
            raise ValueError
        return read_tar(data)
    if ecosystem == "Packagist":
        url = "https://repo.packagist.org/p2/" + quote(name.lower(), safe="/") + ".json"
        doc = json.loads(fetch(url))
        groups = doc.get("packages") if isinstance(doc, dict) else None
        rows = groups.get(name.lower()) if isinstance(groups, dict) else None
        chosen = next((one for one in rows if isinstance(one, dict)
                       and one.get("version") in (version, "v" + version)), None) if isinstance(rows, list) else None
        dist = chosen.get("dist") if isinstance(chosen, dict) else None
        if not isinstance(dist, dict) or not isinstance(dist.get("url"), str):
            raise ValueError
        data = fetch(dist["url"])
        expected = dist.get("shasum")
        if not isinstance(expected, str) or digest(data, "sha1") != expected.lower():
            raise ValueError
        if (dist.get("type") or "").endswith("zip") or ".zip" in dist["url"]:
            return read_zip(data)
        return read_tar(data)
    raise ValueError


verified, files = False, []
try:
    files = download()
    mark_stages(files, stages if isinstance(stages, list) else [])
    verified = True
except Exception:
    verified, files = False, []
sys.stdout.write(json.dumps({"verified": verified,
                             "files": [[one[0], base64.b64encode(one[1]).decode(), one[2]] for one in files]}))
"""


# --- Las fechas de publicación, de cada registro oficial, dentro de la VM ---

DATE_QUERY = r"""
import base64, email.utils, gzip, json, sys, urllib.parse, urllib.request
from datetime import datetime

query = json.loads(base64.b64decode(sys.stdin.buffer.read()).decode())
ecosystem, name, version = query
AGENT = {"User-Agent": "mac-code-guard sandbox"}
LIMIT = 64_000_000


def get(url):
    request = urllib.request.Request(url, headers=AGENT)
    with urllib.request.urlopen(request, timeout=20) as response:
        data = response.read(LIMIT + 1)
        if len(data) > LIMIT:
            raise ValueError
        if response.headers.get("Content-Encoding", "") == "gzip":
            data = gzip.decompress(data)
        return data, response.headers


def day_of(value):
    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        datetime.fromisoformat(value[:10])
    except ValueError:
        return None
    return value[:10]


quote = urllib.parse.quote
day = None
try:
    if ecosystem == "npm":
        doc = json.loads(get("https://registry.npmjs.org/" + quote(name, safe=""))[0])
        times = doc.get("time") if isinstance(doc, dict) else None
        day = day_of(times.get(version)) if isinstance(times, dict) else None
    elif ecosystem == "PyPI":
        url = "https://pypi.org/pypi/" + quote(name, safe="") + "/" + quote(version, safe="") + "/json"
        doc = json.loads(get(url)[0])
        rows = doc.get("urls") if isinstance(doc, dict) else None
        if isinstance(rows, list) and rows and isinstance(rows[0], dict):
            day = day_of(rows[0].get("upload_time_iso_8601") or rows[0].get("upload_time"))
    elif ecosystem == "Go":
        escape = lambda text: "".join(("!" + c.lower()) if "A" <= c <= "Z" else c for c in text)
        tagged = version if version.startswith("v") else "v" + version
        url = "https://proxy.golang.org/" + escape(name) + "/@v/" + escape(tagged) + ".info"
        doc = json.loads(get(url)[0])
        day = day_of(doc.get("Time")) if isinstance(doc, dict) else None
    elif ecosystem == "crates.io":
        url = "https://crates.io/api/v1/crates/" + quote(name, safe="") + "/" + quote(version, safe="")
        doc = json.loads(get(url)[0])
        one = doc.get("version") if isinstance(doc, dict) else None
        day = day_of(one.get("created_at")) if isinstance(one, dict) else None
    elif ecosystem == "Packagist":
        url = "https://repo.packagist.org/p2/" + quote(name.lower(), safe="/") + ".json"
        doc = json.loads(get(url)[0])
        groups = doc.get("packages") if isinstance(doc, dict) else None
        rows = groups.get(name.lower()) if isinstance(groups, dict) else None
        for row in rows if isinstance(rows, list) else ():
            if isinstance(row, dict) and row.get("version") in (version, "v" + version):
                day = day_of(row.get("time"))
                break
    elif ecosystem == "RubyGems":
        url = ("https://rubygems.org/api/v2/rubygems/" + quote(name, safe="")
               + "/versions/" + quote(version, safe="") + ".json")
        doc = json.loads(get(url)[0])
        if isinstance(doc, dict):
            day = day_of(doc.get("version_created_at") or doc.get("created_at"))
    elif ecosystem == "NuGet":
        url = ("https://api.nuget.org/v3/registration5-semver1/" + quote(name.lower(), safe="")
               + "/" + quote(version.lower(), safe="") + ".json")
        doc = json.loads(get(url)[0])
        if isinstance(doc, dict):
            day = day_of(doc.get("published"))
            one = doc.get("catalogEntry")
            if day is None and isinstance(one, dict):
                day = day_of(one.get("published"))
    elif ecosystem == "Maven" and ":" in name:
        group, _, artifact = name.partition(":")
        url = ("https://repo1.maven.org/maven2/" + group.replace(".", "/") + "/" + quote(artifact, safe="")
               + "/" + quote(version, safe="") + "/" + quote(artifact + "-" + version, safe="") + ".pom")
        request = urllib.request.Request(url, method="HEAD", headers=AGENT)
        with urllib.request.urlopen(request, timeout=20) as response:
            stamp = response.headers.get("Last-Modified")
        if stamp:
            day = email.utils.parsedate_to_datetime(stamp).date().isoformat()
except Exception:
    day = None
sys.stdout.write(json.dumps({"date": day}))
"""



# --- Lo que la sesión le pide a la VM: lectura, inventario y paquetes ---


def _indicators() -> Dict[str, str]:
    """Las variables de src/lib/indicators.zsh, que viajan a la VM para el lector."""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib", "indicators.zsh")
    with open(path, encoding="utf-8") as stream:
        return indicators_env(stream.read())


class WatchTools:
    """El `Tools` de guest/watch.py: el observador corre en la VM como root, fuera del instalador."""

    def __init__(self, cli, machine, tools):
        self._cli = cli
        self._machine = machine
        self._tools = tools

    def pinned(self, program, version, run):
        return self._tools.pinned(program, version, run)

    def install(self, root, manager, run):
        from guest.watch import AUTOSTART_ROOTS, TRAP_FILES, TRAP_ROOTS, Event, ObserverLost
        gateway = self._cli._gateway(self._machine)
        if gateway is None or not self._cli._proxy_port:
            raise ObserverLost()
        left = run.deadline - time.monotonic()
        if left <= 2.0:
            raise TimeoutError
        request = {
            "root": FOLDER, "folder": root.folder, "manager": manager,
            "home": HOME, "gateway": gateway, "proxy_port": self._cli._proxy_port,
            "seconds": max(1.0, left - 3.0),
            "traps": {"roots": list(TRAP_ROOTS), "files": list(TRAP_FILES)},
            "autostart": {"roots": list(AUTOSTART_ROOTS), "files": []},
        }
        payload = json.dumps(request).encode()
        code, out, _ = self._cli._cli(
            "exec", "--user", "0", "-i", self._machine, "python3", "-I", "-B", OBSERVER,
            timeout=left, input=payload)
        for line in out.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                value = json.loads(line)
            except ValueError:
                raise ObserverLost() from None
            if not isinstance(value, dict):
                raise ObserverLost()
            kind = value.get("kind")
            if kind == "lost":
                raise ObserverLost()
            if kind == "timeout":
                raise TimeoutError
            if kind == "failed":
                raise ValueError("la instalación falló")
            if kind == "end":
                try:
                    yield Event("end", seq=int(value.get("seq")))
                except (TypeError, ValueError):
                    raise ObserverLost() from None
                return
            try:
                fields = {name: value[name] for name in
                          ("kind", "seq", "proc", "pid", "parent", "program", "path", "mode", "name", "package")}
                if not isinstance(fields["seq"], int) or not isinstance(fields["proc"], int):
                    raise ValueError
                yield Event(**fields)
            except (KeyError, TypeError, ValueError):
                raise ObserverLost() from None
        raise ObserverLost()


class _Ahead:
    """Pide fechas y archivos de varios paquetes a la vez; collect los pide de a uno.

    Cada pedido es un `container exec` (o dos); de a uno, un proyecto de casientos de
    paquetes no entra en el plazo de lectura. Los resultados se entregan en el orden que
    pida collect, y si el plazo vence las tareas pendientes se cancelan.
    """

    WORKERS = 4

    def __init__(self, tools, entries, run, code=True):
        from concurrent.futures import ThreadPoolExecutor
        self._tools = tools
        self._run = run
        self._pool = ThreadPoolExecutor(max_workers=self.WORKERS, thread_name_prefix="mcg-collect")
        self._dates = {}
        self._archives = {}
        for entry in entries:
            if entry.direct and entry.origin == "registry":
                self._dates[entry] = self._pool.submit(self._date, entry)
            if code:
                self._archives[entry] = self._pool.submit(self._archive, entry)

    def _date(self, entry):
        try:
            return self._tools.official_date(entry, self._run)
        except Exception:
            return None

    def _archive(self, entry):
        from guest.packages import Archive
        try:
            return self._tools.archive(entry, self._run)
        except Exception:
            return Archive(entry, False, ())

    def pinned(self, program, version, run):
        return self._tools.pinned(program, version, run)

    def osv(self, entries, run):
        return self._tools.osv(entries, run)

    def official_date(self, entry, run):
        future = self._dates.get(entry)
        if future is None:
            return None
        try:
            return future.result()
        except Exception:
            return None

    def archive(self, entry, run):
        future = self._archives.get(entry)
        if future is None:
            raise ValueError("sin paquete")
        return future.result()

    def close(self):
        self._pool.shutdown(wait=False, cancel_futures=True)


class AppleGuest:
    """El puente de datos de `session.Session` para una máquina de Apple `container` ya creada."""

    def __init__(self, cli, machine, image):
        self.image = image
        identity = machine.id if isinstance(machine, Machine) else machine
        self._tools = VMSources(cli, identity)
        self._watch = WatchTools(cli, identity, self._tools)
        self._reader = GuestSession(cli, identity, _indicators(), image)
        self._inventory = None

    def cancelled(self) -> bool:
        return False

    def read(self, run):
        return self._reader.read(run)

    def inventory(self, run):
        from guest.packages import inventory
        self._inventory = inventory(FOLDER, self._tools, run)
        return self._inventory

    def collect(self, inventory, run, code=True):
        import advisories
        entries = tuple(dict.fromkeys(inventory.entries))
        ahead = _Ahead(self._tools, entries, run, code)
        try:
            return advisories.collect(inventory, ahead, run, code)
        finally:
            ahead.close()

    def observe(self, plan, run):
        from guest import watch
        return watch.observe(plan, run, self._watch)

    def installed(self, run):
        from guest.packages import Entry, Inventory
        left = run.deadline - time.monotonic()
        if left <= 1.0:
            return None
        code, out, _ = self._tools._run(
            ["python3", "-I", "-B", INSTALLED, FOLDER], timeout=left)
        if code != 0:
            return None
        try:
            rows = json.loads(out)
        except ValueError:
            return None
        if not isinstance(rows, list) or len(rows) > 20_000:
            return None
        known = set()
        if self._inventory is not None:
            known = {(one.ecosystem, one.name, one.version) for one in self._inventory.entries}
        entries = []
        for row in rows:
            try:
                name, version, manifest, origin = row["name"], row["version"], row["manifest"], row["origin"]
            except (KeyError, TypeError):
                return None
            if not all(isinstance(one, str) for one in (name, version, manifest, origin)):
                return None
            if origin not in ("registry", "url", "git", "local") or not manifest:
                origin = "registry"
            entry = Entry("npm", name, version, False, origin, manifest, ())
            if ("npm", name, version) not in known:
                entries.append(entry)
        return Inventory(tuple(entries), ())
