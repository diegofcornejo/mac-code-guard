"""El adaptador de Colima: una máquina virtual propia por análisis, con el runtime containerd.

Colima es el motor alternativo cuando Apple `container` no está o no se puede usar. Cada análisis crea
su perfil privado (`mcg-<id>`, corto para que quepa en los sockets de Lima) con `--runtime containerd`,
sin activar el contexto de Docker de la persona, sin tocar ~/.ssh/config, sin montar carpetas de la Mac
y sin reenviar puertos. El perfil y el runtime de la persona (aunque sea `docker`) no se tocan: el
cortafuegos vive dentro de esta VM, fuera del contenedor, y la imagen se carga en su containerd.

El adaptador es dueño de un registro en disco de sus máquinas. Crea y registra en una sola operación
(la entrada se escribe de una vez, antes de crear la VM), así una interrupción entre `create` y la
escritura del diario de la sesión no deja una máquina huérfana: el siguiente `create` reclama las suyas
del registro, y `inspect` acredita identidad Y espacio exclusivo, no basta un prefijo.

`CLI` es el `Backend` de verdad: arma las órdenes con el CLI de Colima y `colima ssh` + `nerdctl`.
Las órdenes del experimento del 25/12 se conservan tal cual. La imagen del guard se guarda una vez en
una caché privada de la Mac (un archivo OCI) y se carga en cada perfil nuevo.
"""
import ipaddress
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
from typing import NamedTuple, Protocol, Tuple

from apple_container import (
    GuestTransport, HOME as GUEST_HOME, INIT, PROBE_NAMES, PROBE_SCRIPT, _Listener, _disk_gb,
    _lan_address, _memory_mb, parse_probe, stage_context, IMAGE_NAME, OWN_IMAGE, OWN_TAG)
from checkout import Transport
from engine import Capabilities, Machine, Ownership, Proof, Receipt, Unusable
from guest.isolation import Probes, Result, verify_isolation
from image import Image
from protocol import Run

MIN_VERSION = "0.10.3"            # la mínima probada (experimento del 25/12)
PROFILE_PREFIX = "mcg"            # perfil privado, aparte del de la persona
PROFILE = re.compile(re.escape(PROFILE_PREFIX) + r"-[0-9a-f]{16}")
BUILD_PREFIX = "mcg-build"        # perfil temporal para armar la imagen; nunca entra en el registro
BUILD_PROFILE = re.compile(re.escape(BUILD_PREFIX) + r"-[0-9a-f]{12}")
READ_MEMORY_GB = 2                # §6.5: la lectura
INSTALL_MEMORY_GB = 4             # §6.5: la instalación, sin pasar de un cuarto de la Mac
DISK_GB = 10                      # el disco de la VM, como en el experimento
SPACE_MARKER = "guard-space"      # dentro del espacio exclusivo, demuestra que es el del adaptador
BRIDGE = "nerdctl0"               # la interfaz del puente de nerdctl en la VM
CONTAINERFILE = os.path.join("src", "repos", "sandbox", "Containerfile")
CACHE_FOLDER = ("Library", "Caches", "mac-code-guard-sandbox")
OWN_COPY = re.compile(re.escape(IMAGE_NAME) + "_" + OWN_TAG + r"\.tar")  # como las nombra cache_path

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
USER = re.compile(r"[0-9]+(?::[0-9]+)?")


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


def firewall_rules(gateway: str, port: int) -> str:
    """La regla `nft` de la VM de Colima: el contenedor solo sale al proxy de la Mac, por su puente.

    Se aplica en la VM, fuera del contenedor: lo que entra por `nerdctl0` solo puede ir a la IP de la
    Mac por el puerto del proxy; lo demás se descarta, también lo que va a la propia VM y a DNS.
    """
    return (
        "table inet mcg\n"
        "delete table inet mcg\n"
        "table inet mcg {\n"
        "  chain sale {\n"
        "    type filter hook forward priority -10; policy accept;\n"
        f'    iifname "{BRIDGE}" ip daddr {gateway} tcp dport {port} accept\n'
        f'    iifname "{BRIDGE}" counter drop\n'
        "  }\n"
        "  chain entra {\n"
        "    type filter hook input priority -10; policy accept;\n"
        f'    iifname "{BRIDGE}" counter drop\n'
        "  }\n"
        "}\n")


MIN_FREE_MB = 512  # memoria libre mínima para arrancar la VM; el límite de la VM es memory_gb


def _resources_problem(resources, memory_gb: int) -> str:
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


def _enough(resources, memory_gb: int) -> bool:
    """La Mac alcanza para la fase: algo de memoria libre, disco de sobra, y la instalación no pasa de un cuarto."""
    return _resources_problem(resources, memory_gb) == ""


class Colima:
    """Adaptador de Colima para el contrato `Engine`."""

    NAME = "Colima"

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
        problem = _resources_problem(self._backend.resources(), memory_gb)
        if problem:
            raise Unusable("No hay recursos suficientes para el sandbox: " + problem)
        # Dieciséis hex alcanzan para no repetirse, y el nombre queda corto para los sockets de Lima.
        machine_id = PROFILE_PREFIX + "-" + run.id[:16]
        if PROFILE.fullmatch(machine_id) is None:
            raise ValueError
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

    def bridge(self, machine: Machine, image: Image):
        """El puente de datos de la sesión: la misma imagen y el mismo código que Apple container,
        ejecutado con `nerdctl exec` dentro del contenedor de la VM de Colima."""
        if not isinstance(machine, Machine):
            raise ValueError
        from apple_container import AppleGuest
        return AppleGuest(self._backend, machine, image)

    def prepare(self, say=None) -> bool:
        """Deja lista la imagen del sandbox en la caché privada: si falta la de este código, la arma en una VM temporal."""
        image_ready = getattr(self._backend, "image_ready", None)
        build_image = getattr(self._backend, "build_image", None)
        if not callable(image_ready) or not callable(build_image):
            return False
        reference = getattr(self._backend, "_reference", "")
        if not reference:
            return False
        if image_ready(reference):
            return True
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
        if isinstance(machine, Machine) and PROFILE.fullmatch(machine.id) is not None:
            self._backend.stop(machine)

    def destroy(self, machine: Machine) -> Receipt:
        if not isinstance(machine, Machine) or PROFILE.fullmatch(machine.id) is None:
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


# --- El CLI: lo que Colima hace de verdad ---

COLIMA_PATHS = ("/opt/homebrew/bin/colima", "/usr/local/bin/colima", "/usr/bin/colima")


def find_colima() -> str:
    """La ruta del CLI de Colima, o "" si no está instalado."""
    for path in COLIMA_PATHS:
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    found = shutil.which("colima")
    return found if found and os.path.isfile(found) and os.access(found, os.X_OK) else ""


def cache_path(reference: str) -> str:
    """La copia privada de la imagen del sandbox que se carga en cada perfil de Colima."""
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", reference or "") or "image"
    return os.path.join(os.path.expanduser("~"), *CACHE_FOLDER, safe + ".tar")


def _colima_home() -> str:
    return os.path.join(os.path.expanduser("~"), ".colima")


def _profile_paths(profile: str) -> Tuple[str, ...]:
    home = _colima_home()
    return (
        os.path.join(home, profile),
        os.path.join(home, "_lima", "colima-" + profile),
        os.path.join(home, "_lima", "_disks", "colima-" + profile),
        os.path.join(home, "_store", "colima-" + profile + ".json"),
    )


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


def _run_file(words, path, timeout=120.0, env=None):
    """Como `_run`, pero manda un archivo por la entrada estándar sin cargarlo en memoria."""
    try:
        with open(path, "rb") as stream:
            done = subprocess.run(
                words, stdin=stream, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                timeout=timeout, env=env)
    except (OSError, subprocess.SubprocessError):
        return -1, "", ""
    return (
        done.returncode,
        done.stdout.decode("utf-8", "replace"),
        done.stderr.decode("utf-8", "replace"))


def _run_to_file(words, path, timeout=120.0, env=None):
    """Como `_run`, pero guarda la salida normal en un archivo sin cargarla en memoria."""
    try:
        with open(path, "wb") as stream:
            done = subprocess.run(
                words, stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.PIPE,
                timeout=timeout, env=env)
    except (OSError, subprocess.SubprocessError):
        return -1, "", ""
    return done.returncode, "", done.stderr.decode("utf-8", "replace")


def _valid_image_tar(path) -> bool:
    """Si el archivo tiene la forma de un archivo de imagen que `nerdctl load` puede leer."""
    try:
        if not os.path.isfile(path) or os.path.getsize(path) <= 0:
            return False
        names = set()
        with tarfile.open(path, "r:*") as archive:
            for member in archive:
                names.add(member.name.lstrip("./"))
                if len(names) > 100_000:
                    return False
    except (OSError, tarfile.TarError):
        return False
    return (("index.json" in names or "manifest.json" in names)
            and any(name.startswith("blobs/") for name in names))


class CLI:
    """El `Backend` de verdad: las órdenes de Colima por su CLI, y `nerdctl` dentro de la VM.

    `reference` es la imagen del guard que se carga en el containerd del perfil. `proxy_port` es el
    puerto del proxy del guard en la Mac: el único que el cortafuegos de la VM deja pasar.
    """

    def __init__(self, reference: str, proxy_port: int = 0, pins=None, colima_path: str = "", cache: str = ""):
        self._reference = reference
        self._proxy_port = proxy_port if isinstance(proxy_port, int) else 0
        self._pins = pins if pins is not None else {}
        self._colima = colima_path or find_colima()
        self._cache = cache or cache_path(reference)

    # --- el CLI de Colima y la sesión con la VM ---

    def _colima_run(self, *args, timeout=120.0, input=None, env=None):
        return _run([self._colima, *args], timeout=timeout, input=input, env=env)

    def _ssh(self, profile, *command, timeout=120.0, input=None):
        return _run([self._colima, "ssh", "-p", profile, "--", *command], timeout=timeout, input=input)

    def _exec(self, args, timeout=120.0, input=None, env=None):
        """Traduce `exec` al de `nerdctl` dentro de la VM, para reusar las herramientas del invitado."""
        if not self._colima:
            return -1, "", ""
        user = "1000:1000"
        envs = []
        interactive = False
        index = 0
        while index < len(args) and args[index].startswith("-"):
            flag = args[index]
            if flag == "-i":
                interactive = True
                index += 1
            elif flag in ("--user", "-u"):
                if index + 1 >= len(args):
                    return -1, "", ""
                user = args[index + 1]
                index += 2
            elif flag in ("-e", "--env"):
                if index + 1 >= len(args):
                    return -1, "", ""
                envs.append(args[index + 1])
                index += 2
            else:
                return -1, "", ""
        if index >= len(args):
            return -1, "", ""
        machine, command = args[index], args[index + 1:]
        if not command or PROFILE.fullmatch(machine) is None or USER.fullmatch(user) is None:
            return -1, "", ""
        remote = ["sudo", "-n", "nerdctl", "exec", "--user", user]
        for item in envs:
            remote += ["-e", item]
        if interactive:
            remote += ["-i"]
        remote += [machine, *command]
        return _run([self._colima, "ssh", "-p", machine, "--", *remote],
                    timeout=timeout, input=input, env=env)

    def _cli(self, *args, timeout=120.0, input=None, env=None):
        """La interfaz que usan las herramientas del invitado (como el CLI de Apple container)."""
        if args and args[0] == "exec":
            return self._exec(args[1:], timeout=timeout, input=input, env=env)
        return self._colima_run(*args, timeout=timeout, input=input, env=env)

    def _gateway(self, machine_id):
        """La IP de la Mac vista desde la VM: el gateway por defecto de la VM."""
        if PROFILE.fullmatch(machine_id) is None:
            return None
        code, out, _ = self._ssh(machine_id, "ip", "-4", "route", timeout=30)
        if code != 0:
            return None
        for line in out.splitlines():
            pieces = line.split()
            if len(pieces) >= 3 and pieces[0] == "default" and pieces[1] == "via":
                try:
                    return str(ipaddress.IPv4Address(pieces[2]))
                except ValueError:
                    return None
        return None

    def _vm_addresses(self, machine_id):
        """Las IPv4 de la propia VM (su eth0 y su puente), para comprobar que el contenedor no las ve."""
        code, out, _ = self._ssh(machine_id, "ip", "-4", "-o", "addr", "show", timeout=30)
        if code != 0:
            return ()
        found = []
        for line in out.splitlines():
            pieces = line.split()
            if "inet" not in pieces:
                continue
            position = pieces.index("inet")
            if position + 1 >= len(pieces):
                continue
            address = pieces[position + 1].split("/")[0]
            try:
                parsed = str(ipaddress.IPv4Address(address))
            except ValueError:
                continue
            if not parsed.startswith("127.") and parsed not in found:
                found.append(parsed)
        return tuple(found)

    def _listed(self):
        """Los nombres de perfil que Colima lista, o None si no se pudo preguntar."""
        code, out, _ = self._colima_run("list", "--json", timeout=30)
        if code != 0:
            return None
        names = []
        for line in out.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and isinstance(row.get("name"), str):
                names.append(row["name"])
        return tuple(names)

    def _delete(self, profile):
        """Borra un perfil propio, con sus datos. Solo acepta nombres del guard o de su compilación."""
        if PROFILE.fullmatch(profile) is None and BUILD_PROFILE.fullmatch(profile) is None:
            return False
        if not self._colima:
            return False
        code, _, _ = self._colima_run("delete", profile, "--force", "--data", timeout=120)
        return code == 0

    # --- la imagen: una copia privada en la Mac y su carga en cada perfil ---

    def image_ready(self, reference=None) -> bool:
        path = self._cache if reference in (None, self._reference) else cache_path(reference)
        try:
            return os.path.isfile(path) and os.path.getsize(path) > 0
        except OSError:
            return False

    def _ensure_image(self, profile):
        code, _, _ = self._ssh(profile, "sudo", "-n", "nerdctl", "image", "inspect",
                               self._reference, timeout=60)
        if code == 0:
            return
        if not self.image_ready(self._reference):
            raise Unusable("Falta preparar la imagen del sandbox.")
        code, _, _ = _run_file(
            [self._colima, "ssh", "-p", profile, "--", "sudo", "-n", "nerdctl", "load"],
            self._cache, timeout=300)
        if code != 0:
            raise Unusable("No se pudo cargar la imagen del sandbox.")
        code, _, _ = self._ssh(profile, "sudo", "-n", "nerdctl", "image", "inspect",
                               self._reference, timeout=60)
        if code != 0:
            raise Unusable("No se pudo cargar la imagen del sandbox.")

    def _pack_context(self, context, path):
        with tarfile.open(path, "w") as archive:
            for name in sorted(os.listdir(context)):
                archive.add(os.path.join(context, name), arcname=name)

    def build_image(self, context: str) -> bool:
        """Arma la imagen en una VM temporal con buildkit y deja la copia en la caché privada."""
        if not self._colima or not os.path.isfile(os.path.join(context, CONTAINERFILE)):
            return False
        profile = BUILD_PREFIX + "-" + os.urandom(6).hex()
        work = tempfile.mkdtemp(prefix="mcg-colima-build-")
        folder = os.path.dirname(self._cache)
        tmp_tar = os.path.join(folder, ".imagen-" + os.urandom(6).hex() + ".tmp")
        try:
            os.makedirs(folder, mode=0o700, exist_ok=True)
            code, _, _ = self._colima_run(*start_command(profile, READ_MEMORY_GB)[1:], timeout=1800)
            if code != 0:
                return False
            tar_path = os.path.join(work, "context.tar")
            try:
                self._pack_context(context, tar_path)
            except (OSError, tarfile.TarError):
                return False
            code, _, _ = _run_file(
                [self._colima, "ssh", "-p", profile, "--", "sh", "-c",
                 "rm -rf /tmp/mcg-build && mkdir -p /tmp/mcg-build && tar -xf - -C /tmp/mcg-build"],
                tar_path, timeout=120)
            if code != 0:
                return False
            recipe = "/tmp/mcg-build/" + CONTAINERFILE.replace(os.sep, "/")
            code, _, _ = self._ssh(
                profile, "sudo", "-n", "nerdctl", "build", "-t", self._reference, "-f", recipe,
                "/tmp/mcg-build", timeout=3600)
            if code != 0:
                return False
            code, _, _ = _run_to_file(
                [self._colima, "ssh", "-p", profile, "--", "sudo", "-n", "nerdctl", "save",
                 self._reference], tmp_tar, timeout=600)
            if code != 0 or not _valid_image_tar(tmp_tar):
                return False
            os.replace(tmp_tar, self._cache)
            self._delete_previous(folder)
            return True
        finally:
            self._delete(profile)
            shutil.rmtree(work, ignore_errors=True)
            try:
                os.unlink(tmp_tar)
            except OSError:
                pass

    def _delete_previous(self, folder):
        """Borra las copias anteriores de la imagen del guard, y solo esas."""
        if OWN_IMAGE.fullmatch(self._reference) is None:
            return
        for name in os.listdir(folder):
            if name != os.path.basename(self._cache) and OWN_COPY.fullmatch(name):
                try:
                    os.unlink(os.path.join(folder, name))
                except OSError:
                    pass

    # --- el contrato `Backend` ---

    def version(self) -> str:
        if not self._colima:
            return ""
        code, out, _ = self._colima_run("version", timeout=30)
        if code != 0:
            return ""
        found = _VERSION.search(out)
        return found.group(0).lstrip("v") if found else ""

    def resources(self):
        free, total = _memory_mb()
        return Resources(free, _disk_gb(), total)

    def create(self, profile, command, image):
        if PROFILE.fullmatch(profile) is None:
            raise ValueError
        if not (isinstance(command, tuple) and len(command) >= 3 and command[0] == "colima"
                and command[1] == "start" and command[2] == profile):
            raise ValueError
        if not self._colima:
            raise Unusable("Colima no está instalado.")
        try:
            code, _, _ = self._colima_run(*command[1:], timeout=1800)
            if code != 0:
                raise Unusable("No se pudo crear la máquina del sandbox.")
            self._ensure_image(profile)
            # Las capacidades por defecto quedan para root dentro del contenedor (el observador
            # necesita chown y setuid); el código del proyecto corre como 1000, sin capacidades y
            # con no-new-privileges, y no puede elevarse. SYS_PTRACE es para strace del observador.
            code, _, _ = self._ssh(
                profile, "sudo", "-n", "nerdctl", "run", "-d", "--name", profile,
                "--user", "1000:1000", "--cap-add", "SYS_PTRACE",
                "--security-opt", "no-new-privileges", "--read-only",
                "--tmpfs", "/tmp", "--tmpfs", GUEST_HOME, self._reference, *INIT, timeout=180)
            if code != 0:
                raise Unusable("No se pudo crear la máquina del sandbox.")
            return Machine(profile)
        except Exception:
            self._delete(profile)
            raise

    def apply_firewall(self, machine):
        if PROFILE.fullmatch(machine.id) is None or not (0 < self._proxy_port < 65536):
            return False
        gateway = self._gateway(machine.id)
        if gateway is None:
            return False
        rules = firewall_rules(gateway, self._proxy_port).encode()
        code, _, _ = self._ssh(machine.id, "sudo", "-n", "nft", "-f", "-", timeout=60, input=rules)
        return code == 0

    def probe(self, machine):
        """Las doce pruebas del aislamiento, dentro del contenedor como el usuario del proyecto."""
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
            vm_addresses = self._vm_addresses(machine.id)
            if vm_addresses:
                args += ["-e", "MACGUARD_PROBE_VM=" + ",".join(vm_addresses)]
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
        if PROFILE.fullmatch(machine.id) is None:
            return
        code, _, _ = self._ssh(machine.id, "sudo", "-n", "nerdctl", "stop", "-t", "1",
                               machine.id, timeout=60)
        if code != 0:
            code, _, _ = self._ssh(machine.id, "sudo", "-n", "nerdctl", "kill",
                                   machine.id, timeout=30)
        if code != 0:
            self._colima_run("stop", machine.id, timeout=120)

    def destroy(self, machine, with_data):
        if PROFILE.fullmatch(machine.id) is None:
            return Receipt(False)
        words = ["delete", machine.id, "--force"]
        if with_data:
            words.append("--data")
        code, _, _ = self._colima_run(*words, timeout=120)
        return Receipt(code == 0)

    def data_absent(self, machine):
        if PROFILE.fullmatch(machine.id) is None:
            return False
        if any(os.path.exists(path) for path in _profile_paths(machine.id)):
            return False
        names = self._listed()
        return names is not None and machine.id not in names

    def exists(self, machine):
        if PROFILE.fullmatch(machine.id) is None:
            return False
        names = self._listed()
        if names is None:
            return any(os.path.exists(path) for path in _profile_paths(machine.id))
        return machine.id in names

    def space(self, machine):
        if PROFILE.fullmatch(machine.id) is None:
            return ""
        return os.path.join(_colima_home(), machine.id)
