"""Dobles en memoria para las pruebas del análisis: motor, transporte, sesión, reloj, red y progreso.

Todo es inerte: sin red, sin DNS, sin motores, gestores ni paquetes reales, sin ejecutar nada del
repositorio. Cada doble anota lo que se le pide, para comprobar el orden de las fases.
"""
import io
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/repos"))

import advisories
import proxy
from analysis import Clock, Progress, Request, Services, Session
from checkout import Refs, SSHProof
from engine import Capabilities, Engine, Machine, Ownership, Proof, Receipt
from guest.checkout import Omissions
from guest.packages import Inventory
from guest.watch import Batch as WatchBatch
from image import Image
from protocol import Batch, Run

TIP = "a" * 40
IP = "93.184.216.34"


class FakeTransport:
    """El canal de datos con la máquina, como en `test_sandbox_checkout.py` pero solo público."""

    def __init__(self, commit=TIP):
        self.commit = commit
        self.pins = []
        self.materialized = []

    def isolated_guest(self, run):
        return True

    def resolve(self, name):
        return (IP,)

    def pin(self, run, route):
        self.pins.append(route)
        return True

    def pin_ssh(self, run, route):
        return SSHProof(run.id, route.url, route.endpoint, "repo.example",
                        forwarding=False, redirects=False, inherited_config=False,
                        host_only=True, isolated_credentials=True)

    def refs(self, route, directory):
        return Refs("main", (("main", self.commit),))

    def download(self, route, directory, ref, policy):
        return self.commit

    def pack_tip(self, directory, commit):
        return io.BytesIO(b"PACKdatos")

    def import_stdin(self, blocks):
        return self.commit

    def verify_commit(self, commit):
        return self.commit

    def checkout_detached(self, commit, policy):
        self.materialized.append(commit)
        return self.commit

    def skipped(self):
        return Omissions(False, False)


class FakeEngine:
    """Anota cada operación y devuelve lo que se le pide."""

    def __init__(self, capabilities=Capabilities(True)):
        self.capabilities = capabilities
        self.proof = Proof(True)
        self.receipt = Receipt(True)
        self.transport_obj = FakeTransport()
        self.calls = []
        self.machine = Machine("máquina-de-prueba")
        self.created = set()

    def probe(self):
        self.calls.append(("probe",))
        return self.capabilities

    def create(self, run, image):
        self.calls.append(("create", image))
        self.created.add(self.machine.id)
        return self.machine

    def isolate(self, machine, gateway):
        self.calls.append(("isolate", machine))
        return self.proof

    def transport(self, machine):
        self.calls.append(("transport", machine))
        return self.transport_obj

    def cancel(self, machine):
        self.calls.append(("cancel", machine))

    def destroy(self, machine):
        self.calls.append(("destroy", machine))
        return self.receipt

    def inspect(self, machine_id):
        self.calls.append(("inspect", machine_id))
        if machine_id in self.created:
            return Ownership(True, machine_id)
        return Ownership(False, "")

    def names(self):
        return [call[0] for call in self.calls]


class FakeSession:
    """El puente con la máquina, con resultados preparados y el mismo compromiso de `Session`."""

    def __init__(self, raws=(), read_missing=(), inventory=None, adv_batch=None, observe_batch=None,
                 installed=None, get=b""):
        self.image = Image("arm64", "1.0.0", "f" * 64)
        self.raws = tuple(raws)
        self.read_missing = tuple(read_missing)
        self._inventory = inventory if inventory is not None else Inventory((), ())
        self._adv_batch = adv_batch if adv_batch is not None else advisories.Batch((), (), (), True)
        self._observe_batch = observe_batch
        self._installed = Inventory((), ()) if installed is None else installed
        self._get = get
        self.cancelled_flag = False
        self.calls = []

    def cancelled(self):
        return self.cancelled_flag

    def read(self, run):
        self.calls.append(("read",))
        return Batch("read", self.raws, (), self.read_missing)

    def inventory(self, run):
        self.calls.append(("inventory",))
        return self._inventory

    def collect(self, inventory, run, code=True):
        self.calls.append(("collect", code))
        return self._adv_batch

    def observe(self, plan, run):
        self.calls.append(("observe",))
        return self._observe_batch

    def installed(self, run):
        self.calls.append(("installed",))
        return self._installed

    def get(self, url, seconds, limit):
        return self._get

    def folder(self):
        return None

    def names(self):
        return [call[0] for call in self.calls]


class FakeClock:
    def __init__(self, today=date(2026, 5, 1)):
        self._today = today

    def today(self):
        return self._today


class FakeProgress:
    def __init__(self):
        self.calls = []

    def phase(self, name):
        self.calls.append(name)


class FakeNetwork:
    def resolve(self, name):
        return (IP,)

    def connect(self, ip, port):
        return lambda: None

    def stop(self):
        pass


def services(engine=None, session=None, clock=None, consent=None, progress=None):
    """Un `Services` listo, con dobles por defecto. `network` va aparte para mirar sus eventos."""
    engine = engine or FakeEngine()
    session = session or FakeSession()
    clock = clock or FakeClock()
    consent = consent if consent is not None else (lambda url: False)
    progress = progress or FakeProgress()
    return engine, session, Services(engine, clock, proxy.Network(FakeNetwork().resolve,
                                                                  FakeNetwork().connect,
                                                                  FakeNetwork().stop),
                                     session, consent, progress)
