"""El adaptador de Colima: el único motor de esta entrega, modelado sin arrancarlo.

Colima es el motor elegido porque hay evidencia local (la prueba del 25/12 con 0.10.3). Este módulo
modela el contrato `Engine` con un `Backend` inyectable: las órdenes exactas se copian del experimento
y se contrastan con la versión autorizada, y nada se ejecuta de verdad. Colima cambia cosas de la
persona si no se le dice que no —el contexto activo de Docker y ~/.ssh/config—, así que cada perfil se
crea con --activate=false --ssh-config=false --mount none --ssh-agent=false --port-forwarder none y
nunca se toca el perfil de la persona.

El adaptador es dueño de un registro en disco de sus máquinas. Crea y registra en una sola operación
(la entrada se escribe de una vez, antes de crear la VM), así una interrupción entre `create` y la
escritura del diario de la sesión no deja una máquina huérfana: el siguiente `create` reclama las suyas
del registro, y `inspect` acredita identidad Y espacio exclusivo, no basta un prefijo.
"""
import os
import re
from typing import NamedTuple, Protocol, Tuple

from checkout import Transport
from engine import Capabilities, Machine, Ownership, Proof, Receipt, Unusable
from guest.isolation import Probes, verify_isolation
from image import Image
from protocol import Run

MIN_VERSION = "0.10.3"            # la mínima probada (experimento del 25/12)
PROFILE_PREFIX = "mac-code-guard"  # perfil privado, aparte del de la persona
READ_MEMORY_GB = 2                # §6.5: la lectura
INSTALL_MEMORY_GB = 4             # §6.5: la instalación, sin pasar de un cuarto de la Mac
DISK_GB = 10                      # el disco de la VM, como en el experimento
SPACE_MARKER = "guard-space"      # dentro del espacio exclusivo, demuestra que es el del adaptador

# Las órdenes exactas del experimento, salvo la memoria que depende de la fase. El perfil se crea
# sin activación de contexto, cambios de ssh, carpetas, agente ni reenvío de puertos.
CREATE_FLAGS = (
    "--runtime", "containerd",
    "--cpu", "2",
    "--disk", "10",
    "--vm-type", "vz",
    "--mount", "none",
    "--activate=false",
    "--ssh-config=false",
    "--ssh-agent=false",
    "--port-forwarder", "none",
)

_VERSION = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")
# La forma exacta de un perfil del guard: solo así se toca el sistema de archivos a partir de un
# nombre. Todo lo demás (un `.tmp` sobrante, un nombre ajeno) no es un perfil y se ignora.
PROFILE = re.compile(re.escape(PROFILE_PREFIX) + r"-[0-9a-f]{32}")


class Resources(NamedTuple):
    memory_mb: int        # memoria libre de la Mac
    disk_gb: int          # disco libre de la Mac
    total_memory_mb: int  # memoria total de la Mac


class Backend(Protocol):
    """Lo que Colima hace de verdad, detrás del contrato. En las pruebas, un doble en memoria."""

    def version(self) -> str: ...
    def resources(self) -> Resources: ...
    def create(self, profile: str, command: Tuple[str, ...], image: Image) -> Machine: ...
    def apply_firewall(self, machine: Machine) -> bool: ...
    def probe(self, machine: Machine) -> Probes: ...
    def transport(self, machine: Machine) -> Transport: ...
    def stop(self, machine: Machine) -> None: ...
    def destroy(self, machine: Machine, with_data: bool) -> Receipt: ...
    def data_absent(self, machine: Machine) -> bool: ...
    def exists(self, machine: Machine) -> bool: ...
    def space(self, machine: Machine) -> str: ...


def _comparable(version):
    """Los tres primeros números de la versión, o None si no se puede fijar. Una versión que no se
    puede comparar no se da por suficiente: nunca se arriesga con algo no probado."""
    if type(version) is not str:
        return None
    match = _VERSION.search(version)
    if not match:
        return None
    return tuple(int(piece) for piece in match.groups())


def start_command(profile: str, memory_gb: int) -> Tuple[str, ...]:
    return ("colima", "start", profile, "--memory", str(memory_gb), *CREATE_FLAGS)


def _enough(resources, memory_gb: int) -> bool:
    """La Mac alcanza para la fase: memoria y disco libres, y la instalación no pasa de un cuarto."""
    if not isinstance(resources, Resources):
        return False
    if resources.memory_mb < memory_gb * 1024 or resources.disk_gb < DISK_GB:
        return False
    if memory_gb == INSTALL_MEMORY_GB and memory_gb * 1024 > resources.total_memory_mb // 4:
        return False
    return True


class Colima:
    """Adaptador de Colima para el contrato `Engine`."""

    def __init__(self, backend: Backend, registry: str):
        self._backend = backend
        self._registry = registry

    # --- el contrato Engine ---

    def probe(self) -> Capabilities:
        version = self._backend.version()
        if _comparable(version) is None or _comparable(version) < _comparable(MIN_VERSION):
            raise Unusable("Colima no está instalado, o es anterior a la versión mínima.")
        return Capabilities(True)

    def create(self, run: Run, image: Image) -> Machine:
        if not isinstance(run, Run) or not isinstance(image, Image):
            raise ValueError
        # Primero, los restos de un análisis anterior: toda máquina del registro es huérfana aquí
        # (una sesión viva tiene la reserva exclusiva y no puede llegar a create).
        for machine_id in list(self._registered()):
            self._reclaim(machine_id)
        memory_gb = INSTALL_MEMORY_GB if "install_bytes" in run.budgets else READ_MEMORY_GB
        if not _enough(self._backend.resources(), memory_gb):
            raise Unusable("No hay recursos suficientes para el sandbox.")
        machine_id = PROFILE_PREFIX + "-" + run.id
        token = os.urandom(16).hex()
        # Registro primero, de una vez: si se interrumpe aquí, queda una entrada sin VM, inofensiva,
        # y si se interrumpe después de crear, la entrada ya está y el siguiente `create` la reclama.
        self._register(machine_id, token)
        try:
            machine = self._backend.create(machine_id, start_command(machine_id, memory_gb), image)
        except Exception:
            self._unregister(machine_id)
            raise
        if not isinstance(machine, Machine):
            self._unregister(machine_id)
            raise ValueError
        self._write_space(machine, token)
        return machine

    def isolate(self, machine: Machine, gateway) -> Proof:
        if not isinstance(machine, Machine) or machine.id not in self._registered():
            return Proof(False)
        # Antes de exponer datos: cortafuegos dentro de la VM, fuera del contenedor.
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
        # Se borra la máquina con sus datos (--force --data) y se verifica la retirada de los datos,
        # no solo de la máquina.
        receipt = self._backend.destroy(machine, with_data=True)
        if not isinstance(receipt, Receipt) or receipt.destroyed is not True:
            return Receipt(False)
        if self._backend.data_absent(machine) is not True:
            return Receipt(False)  # quedaron datos: la retirada no se confirma
        self._unregister(machine.id)
        return Receipt(True)

    def inspect(self, machine_id: str) -> Ownership:
        """Acredita identidad Y espacio exclusivo antes de retirar. Un prefijo no basta, y un nombre
        que no sea un perfil del guard se rechaza antes de tocar el sistema de archivos."""
        if type(machine_id) is not str or PROFILE.fullmatch(machine_id) is None:
            return Ownership(False)
        token = self._token(machine_id)
        if token is None:
            return Ownership(False)
        marker = os.path.join(self._backend.space(Machine(machine_id)), SPACE_MARKER)
        try:
            with open(marker) as stream:
                found = stream.read()
        except OSError:
            return Ownership(False)
        if found != token:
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
            # Nunca hubo VM (un corte entre registrar y crear): solo sobra la entrada, se despeja y
            # no se destruye nada. No es un fallo de borrado de una VM existente.
            self._unregister(machine_id)
            return
        receipt = self._backend.destroy(machine, with_data=True)
        if not isinstance(receipt, Receipt) or receipt.destroyed is not True:
            raise Unusable("Quedó una máquina de un análisis anterior que no se pudo retirar.")
        self._unregister(machine_id)

    def _write_space(self, machine: Machine, token: str) -> None:
        space = self._backend.space(machine)
        os.makedirs(space, exist_ok=True)
        marker = os.path.join(space, SPACE_MARKER)
        tmp = marker + ".tmp"
        with open(tmp, "w") as stream:
            stream.write(token)
        os.replace(tmp, marker)
