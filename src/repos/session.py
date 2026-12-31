"""La sesión de un análisis: una máquina por análisis, con exclusión entre procesos y recuperación.

La Mac hace un solo análisis a la vez. Antes de crear la máquina, la sesión reserva un sitio privado
y atómico en disco (la reserva): si otro proceso ya lo tiene, no se empieza otro análisis. La reserva
guarda solo identificadores y estado mínimo (el id del análisis y el de la máquina); nunca se confía
en rutas ni nombres leídos de ahí: al recuperar, la propiedad la acredita el adaptador con `inspect`,
y sin esa prueba no se retira nada. La limpieza sigue un orden fijo —revocar la salida, cancelar,
destruir la máquina con sus datos, retirar lo temporal propio, verificar la ausencia y liberar la
reserva— y es idempotente: si la retirada no se confirma, la deuda queda para el siguiente inicio.
"""
import json
import os
import tempfile
from typing import Optional

import advisories
from engine import Machine, Ownership, Receipt
from guest.packages import Inventory
from guest.watch import Batch as WatchBatch
from image import Image
from protocol import Batch, Run

# La reserva por defecto vive en lo temporal del sistema; en las pruebas, TMPDIR la aísla.
RESERVE_DIR = "mac-code-guard-sandbox"
LOCK_NAME = "current"
STATE_NAME = "state.json"


class Busy(ValueError):
    """Otro análisis, u otro proceso, ya tiene la reserva exclusiva."""


def _default_root() -> str:
    return os.path.join(tempfile.gettempdir(), RESERVE_DIR)


def _lock_path(root: str) -> str:
    return os.path.join(root, LOCK_NAME)


def _state_path(lock: str) -> str:
    return os.path.join(lock, STATE_NAME)


def _write_state(lock: str, run_id: str, machine_id: str) -> None:
    """Solo identificadores y estado mínimo, de una vez (nunca un estado a medio escribir)."""
    data = json.dumps({"v": 1, "run": run_id, "machine": machine_id})
    tmp = os.path.join(lock, "." + STATE_NAME + ".tmp")
    with open(tmp, "w") as stream:
        stream.write(data)
    os.replace(tmp, _state_path(lock))


def _read_state(lock: str) -> Optional[dict]:
    """Los identificadores de la reserva, sin darlos por buenos: solo para pasarlos a `inspect`."""
    try:
        with open(_state_path(lock)) as stream:
            value = json.load(stream)
    except (OSError, ValueError, RecursionError):
        return None
    if type(value) is not dict or set(value) != {"v", "run", "machine"} or value.get("v") != 1:
        return None
    if type(value["run"]) is not str or type(value["machine"]) is not str:
        return None
    return value


def _release(lock: str) -> None:
    """Retira lo temporal propio y libera la reserva. Idempotente: no falla si ya no está."""
    try:
        os.unlink(_state_path(lock))
    except OSError:
        pass
    try:
        os.rmdir(lock)  # solo se libera si queda vacía: la ausencia queda verificada
    except OSError:
        pass


class Session:
    """La sesión real: cumple el contrato `Session` de `analysis` y además cierra el análisis.

    Los métodos de datos devuelven resultados vacíos mientras el motor es simulado; el adaptador real
    (tarea 10) los trae por el canal de control ya validado (`protocol.receive`).
    """

    DATA = "~/Library/Application Support/MacCodeGuard"

    def __init__(self, run: Run, engine, machine: Machine, image: Image, lock: str, guest=None):
        self._run = run
        self._engine = engine
        self.machine = machine
        self.image = image
        self._lock = lock
        self._guest = guest
        self.has_data = guest is not None
        self._closed = False
        self._receipt = Receipt(False)

    # --- El contrato `Session` de la tarea 8: image, cancelled, read, inventory, collect,
    #     observe, installed, get y folder. Simulado: sin máquina real no hay datos. ---

    def cancelled(self) -> bool:
        return self._run.cancelled()

    def read(self, run: Run) -> Batch:
        if self._guest is None:
            return Batch("read", (), (), ())
        return self._guest.read(run)

    def inventory(self, run: Run) -> Inventory:
        if self._guest is None:
            return Inventory((), ())
        return self._guest.inventory(run)

    def collect(self, inventory: Inventory, run: Run, code: bool = True) -> advisories.Batch:
        if self._guest is None:
            return advisories.Batch((), (), (), True)
        return self._guest.collect(inventory, run, code)

    def observe(self, plan, run: Run) -> WatchBatch:
        if self._guest is None:
            return WatchBatch((), (0, 0), True, (), plan.left_out)
        return self._guest.observe(plan, run)

    def installed(self, run: Run):
        if self._guest is None:
            return None
        return self._guest.installed(run)

    def get(self, url: str, seconds: float, limit: int) -> bytes:
        """Descarga de la Mac: la lista pública y RDAP. En la sesión sin máquina no sale nada."""
        import domain_checks
        if self._guest is None:
            return b""
        return domain_checks.ask_server(url, seconds, limit)

    def folder(self):
        """La carpeta de datos de la persona, para la lista pública. None si no hay."""
        from store import Store
        if self._guest is None:
            return None
        try:
            return Store(os.path.expanduser(self.DATA))
        except Exception:
            return None

    # --- El ciclo de vida ---

    def close(self) -> Receipt:
        """Limpia en orden fijo y libera la reserva. Idempotente; si la retirada no se confirma,
        la deuda (la reserva con su máquina) queda para que `recover` lo intente de nuevo."""
        if self._closed:
            return self._receipt
        self._closed = True
        try:
            if self._run.cancelled():
                self._engine.cancel(self.machine)
        except Exception:
            pass
        receipt = Receipt(False)
        try:
            receipt = self._engine.destroy(self.machine)
        except Exception:
            receipt = Receipt(False)
        if type(receipt) is not Receipt:
            receipt = Receipt(False)
        self._receipt = receipt
        if receipt.destroyed is True:
            _release(self._lock)
        return self._receipt


def begin(run: Run, engine, image: Optional[Image] = None, reserve: Optional[str] = None) -> Session:
    """Reserva el sitio exclusivo, crea la máquina y devuelve la sesión. Sin la reserva, no se crea nada."""
    if not isinstance(run, Run):
        raise ValueError
    if image is None:
        image = Image("arm64", "0.0.0", "0" * 64)  # simulado; el adaptador real usa la imagen verificada
    elif not isinstance(image, Image):
        raise ValueError
    root = reserve if reserve is not None else _default_root()
    try:
        os.makedirs(root, exist_ok=True)
    except OSError:
        raise Busy() from None
    lock = _lock_path(root)
    try:
        os.mkdir(lock)
    except FileExistsError:
        raise Busy() from None
    except OSError:
        raise Busy() from None
    # La reserva queda registrada sin máquina: si se interrumpe aquí, no hay nada que retirar.
    try:
        _write_state(lock, run.id, "")
    except OSError:
        _release(lock)
        raise Busy() from None
    try:
        machine = engine.create(run, image)
        if not isinstance(machine, Machine):
            raise ValueError
        _write_state(lock, run.id, machine.id)
        bridge = getattr(engine, "bridge", None)
        guest = bridge(machine, image) if callable(bridge) else None
    except Exception:
        _release(lock)
        raise
    return Session(run, engine, machine, image, lock, guest=guest)


def recover(engine, reserve: Optional[str] = None) -> Receipt:
    """Retira los restos de un análisis interrumpido, solo los propios. False si algo no se pudo
    acreditar o retirar: entonces no se debe empezar otro análisis."""
    lock = _lock_path(reserve if reserve is not None else _default_root())
    if not os.path.isdir(lock):
        return Receipt(True)
    state = _read_state(lock)
    if state is None:
        # La reserva existe pero no se entiende: no se retira nada ajeno y se detiene.
        return Receipt(False)
    if state["machine"] == "":
        # Se interrumpió antes de crear la máquina: solo se libera la reserva.
        _release(lock)
        return Receipt(True)
    ownership = engine.inspect(state["machine"])
    if type(ownership) is not Ownership or ownership.mine is not True:
        # Nombre ajeno, enlace o identidad que no coincide: cero borrados.
        return Receipt(False)
    machine = Machine(ownership.identity or state["machine"])
    try:
        receipt = engine.destroy(machine)
    except Exception:
        receipt = Receipt(False)
    if type(receipt) is not Receipt or receipt.destroyed is not True:
        return Receipt(False)  # deuda: la reserva queda para el siguiente intento
    _release(lock)
    return Receipt(True)
