"""El adaptador de Colima y la comprobación de aislamiento, con un doble en memoria.

Todo simulado: sin red, sin DNS, sin motores reales, sin instalar ni arrancar nada, sin ejecutar nada.
Se comprueba que el perfil es privado (nunca se toca el de la persona), que las órdenes copian el
experimento del 25/12, que el aislamiento se demuestra antes de exponer datos y se vuelve a comprobar
si cambia la configuración, y que la retirada borra los datos y no solo la máquina.
"""
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/repos"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import proxy
from engine import Capabilities, Machine, Proof, Receipt
from guest.isolation import Probes, Result, verify_isolation
from image import Image
from protocol import Run

import colima
from colima import CREATE_FLAGS, Colima, INSTALL_MEMORY_GB, READ_MEMORY_GB, Resources, Unusable

TIP_IMAGE = Image("arm64", "1.0.0", "f" * 64)


def a_run(install=False):
    budgets = {"read_bytes": 1_000_000_000}
    if install:
        budgets["install_bytes"] = 2_000_000_000
    return Run("sandbox", time.monotonic() + 1000.0, budgets, lambda: False)


def a_gateway():
    run = a_run()
    peer = proxy.Peer(run)
    network = proxy.Network(lambda name: ("93.184.216.34",),
                            lambda ip, port: (lambda: None),
                            lambda: None)
    return proxy.serve(run, peer, network)


def all_ok():
    good = Result(True, True)
    return Probes(good, good, good, good, good, good, good, good, good, good, good, good)


def command_for(profile, memory_gb):
    return ("colima", "start", profile, "--memory", str(memory_gb), *CREATE_FLAGS)


class FakeBackend:
    """Doble en memoria de Colima: versión, recursos, perfiles, cortafuegos y comprobaciones.

    `spaces_root` hace determinista el espacio exclusivo de cada máquina (como ~/.colima/<perfil>),
    para que dos adaptadores que simulan dos procesos vean el mismo disco.
    """

    def __init__(self, version="0.10.3", resources=None, spaces_root=None):
        self._version = version
        self.resources_value = resources or Resources(8192, 50, 32768)
        self.spaces_root = spaces_root or tempfile.mkdtemp(prefix="colima-spaces-")
        self.created = []        # (perfil, orden, imagen)
        self.data = set()        # máquinas cuyos datos del contenedor existen
        self.leave_data = False  # modela un `colima delete` que no retira los datos
        self.firewalls = []      # máquinas a las que se aplicó el cortafuegos
        self.firewall_ok = True
        self.probes = {}         # máquina -> Probes (o callable)
        self.default_probes = all_ok()
        self.destroyed = []      # (máquina, with_data)
        self.destroy_receipt = Receipt(True)
        self.stopped = []
        self.transport_obj = object()
        self.space_calls = []    # máquinas cuyo espacio exclusivo se pidió (marca un acceso al disco)

    def version(self):
        return self._version

    def resources(self):
        return self.resources_value

    def create(self, profile, command, image):
        self.created.append((profile, command, image))
        self.data.add(profile)
        os.makedirs(os.path.join(self.spaces_root, profile), exist_ok=True)  # la VM existe
        return Machine(profile)

    def apply_firewall(self, machine):
        self.firewalls.append(machine.id)
        return self.firewall_ok

    def probe(self, machine):
        value = self.probes.get(machine.id, self.default_probes)
        return value() if callable(value) else value

    def transport(self, machine):
        return self.transport_obj

    def stop(self, machine):
        self.stopped.append(machine.id)

    def exists(self, machine):
        # La existencia de la VM es estado en disco (compartido entre procesos), no memoria del doble.
        return os.path.isdir(os.path.join(self.spaces_root, machine.id))

    def destroy(self, machine, with_data):
        self.destroyed.append((machine.id, with_data))
        if not self.exists(machine):
            return Receipt(False)  # `colima delete` sobre un perfil inexistente devuelve distinto de 0
        if with_data and not self.leave_data:
            self.data.discard(machine.id)
            shutil.rmtree(os.path.join(self.spaces_root, machine.id), ignore_errors=True)
        # Con leave_data no se retira nada: la VM y su espacio quedan, y el guard lo detecta en data_absent.
        return self.destroy_receipt

    def data_absent(self, machine):
        return machine.id not in self.data

    def space(self, machine):
        self.space_calls.append(machine.id)
        return os.path.join(self.spaces_root, machine.id)


class ColimaCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.registry = os.path.join(self.root, "registry")
        self.spaces = os.path.join(self.root, "spaces")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def adapter(self, backend=None):
        return Colima(backend or FakeBackend(spaces_root=self.spaces), self.registry)


class ProfilePrivacy(ColimaCase):
    def test_profile_is_private(self):
        # El perfil normal de la persona (default) está activo: crear el propio no debe tocarlo.
        backend = FakeBackend(spaces_root=self.spaces)
        backend.created.append(("default", ("colima", "start", "default"), TIP_IMAGE))  # ya activo
        engine = self.adapter(backend)
        machine = engine.create(a_run(), TIP_IMAGE)
        self.assertTrue(machine.id.startswith("mac-code-guard-"))
        self.assertNotEqual(machine.id, "default")
        # El perfil de la persona no se volvió a crear ni se cambió.
        self.assertTrue(all(profile != "default" for profile, _, _ in backend.created[1:]))

    def test_flags_match_experiment(self):
        # Las órdenes exactas del experimento del 25/12 (motores.md), con la memoria de lectura.
        profile = "mac-code-guard-prueba"
        self.assertEqual(command_for(profile, READ_MEMORY_GB),
                         ("colima", "start", profile, "--memory", "2",
                          "--runtime", "containerd", "--cpu", "2", "--disk", "10", "--vm-type", "vz",
                          "--mount", "none", "--activate=false", "--ssh-config=false",
                          "--ssh-agent=false", "--port-forwarder", "none"))

    def test_install_reserves_memory_from_start(self):
        # Si se va a instalar, la memoria se reserva desde el inicio (4 GB), la lectura aparte (2 GB).
        backend = FakeBackend(spaces_root=self.spaces)
        self.adapter(backend).create(a_run(install=True), TIP_IMAGE)
        _, command, _ = backend.created[-1]
        self.assertEqual(command[3], "--memory")
        self.assertEqual(command[4], str(INSTALL_MEMORY_GB))


class VersionCheck(ColimaCase):
    def test_version_insufficient(self):
        with self.assertRaises(Unusable):
            self.adapter(FakeBackend(version="0.9.0", spaces_root=self.spaces)).probe()

    def test_version_absent(self):
        with self.assertRaises(Unusable):
            self.adapter(FakeBackend(version="", spaces_root=self.spaces)).probe()

    def test_later_version_that_fails_the_check(self):
        # Una versión posterior pasa `probe`, pero si no demuestra el aislamiento no se usa.
        backend = FakeBackend(version="0.11.0", spaces_root=self.spaces)
        engine = self.adapter(backend)
        self.assertEqual(engine.probe(), Capabilities(True))
        backend.firewall_ok = False
        machine = engine.create(a_run(), TIP_IMAGE)
        self.assertFalse(engine.isolate(machine, a_gateway()).isolated)


class CreateCommand(ColimaCase):
    def test_read_uses_two_gigabytes(self):
        backend = FakeBackend(spaces_root=self.spaces)
        self.adapter(backend).create(a_run(), TIP_IMAGE)
        _, command, _ = backend.created[-1]
        self.assertEqual(command, command_for(command[2], READ_MEMORY_GB))

    def test_insufficient_resources_refused(self):
        backend = FakeBackend(resources=Resources(1024, 50, 32768), spaces_root=self.spaces)
        with self.assertRaises(Unusable):
            self.adapter(backend).create(a_run(), TIP_IMAGE)

    def test_install_quarter_of_mac_refused(self):
        # 4 GB no caben en un cuarto de una Mac de 8 GB: no comienza esa fase.
        backend = FakeBackend(resources=Resources(8192, 50, 8192), spaces_root=self.spaces)
        with self.assertRaises(Unusable):
            self.adapter(backend).create(a_run(install=True), TIP_IMAGE)


class Isolation(ColimaCase):
    def test_isolate_applies_firewall_and_probes(self):
        backend = FakeBackend(spaces_root=self.spaces)
        engine = self.adapter(backend)
        machine = engine.create(a_run(), TIP_IMAGE)
        self.assertTrue(engine.isolate(machine, a_gateway()).isolated)
        self.assertEqual(backend.firewalls, [machine.id])

    def test_firewall_failure_stops(self):
        backend = FakeBackend(spaces_root=self.spaces)
        engine = self.adapter(backend)
        machine = engine.create(a_run(), TIP_IMAGE)
        backend.firewall_ok = False
        self.assertFalse(engine.isolate(machine, a_gateway()).isolated)

    def test_contradictory_probe_stops(self):
        # El cortafuegos «quedó aplicado» pero un acceso que debía estar denegado resultó alcanzable.
        backend = FakeBackend(spaces_root=self.spaces)
        engine = self.adapter(backend)
        machine = engine.create(a_run(), TIP_IMAGE)
        contradicting = all_ok()._replace(mac=Result(False, True))
        backend.probes[machine.id] = contradicting
        self.assertFalse(engine.isolate(machine, a_gateway()).isolated)

    def test_verify_isolation_positive_control(self):
        self.assertTrue(verify_isolation(Machine("m"), a_gateway(), probe=lambda m: all_ok()).isolated)

    def test_verify_isolation_dead_gateway(self):
        run = Run("sandbox", time.monotonic() - 1.0, {"read_bytes": 1_000_000_000}, lambda: False)
        peer = proxy.Peer(run)
        gateway = proxy.serve(run, peer, proxy.Network(lambda n: ("93.184.216.34",),
                                                       lambda ip, port: (lambda: None),
                                                       lambda: None))
        self.assertFalse(verify_isolation(Machine("m"), gateway, probe=lambda m: all_ok()).isolated)

    def test_verify_isolation_absent_probe(self):
        missing = all_ok()._replace(proxy=Result(True, False))  # no se ejecutó el control positivo
        proof = verify_isolation(Machine("m"), a_gateway(), probe=lambda m: missing)
        self.assertFalse(proof.isolated)


class Ownership(ColimaCase):
    def test_inspect_identity_and_space(self):
        backend = FakeBackend(spaces_root=self.spaces)
        engine = self.adapter(backend)
        machine = engine.create(a_run(), TIP_IMAGE)
        ownership = engine.inspect(machine.id)
        self.assertTrue(ownership.mine)
        self.assertEqual(ownership.identity, machine.id)

    def test_prefix_is_not_enough(self):
        backend = FakeBackend(spaces_root=self.spaces)
        engine = self.adapter(backend)
        machine = engine.create(a_run(), TIP_IMAGE)
        self.assertFalse(engine.inspect(machine.id + "-falsa").mine)

    def test_foreign_machine_is_not_claimed(self):
        self.assertFalse(self.adapter().inspect("maquina-ajena").mine)

    def test_inspect_rejects_foreign_shape_without_touching_disk(self):
        # Un nombre ajeno (ruta, no hex, largo distinto) se rechaza antes de tocar el sistema de
        # archivos: `space` (que en el doble marca el acceso al disco) no se llega a pedir.
        backend = FakeBackend(spaces_root=self.spaces)
        engine = self.adapter(backend)
        os.makedirs(self.registry, exist_ok=True)
        bad = "mac-code-guard-" + "g" * 32  # no es un perfil del guard (no hex)
        with open(os.path.join(self.registry, bad), "w") as stream:
            stream.write("f" * 32)
        for name in ("../../etc/passwd", "mac-code-guard-../x", bad, "mac-code-guard-" + "a" * 31):
            self.assertFalse(engine.inspect(name).mine)
        self.assertEqual(backend.space_calls, [])

    def test_tampered_space_is_not_claimed(self):
        backend = FakeBackend(spaces_root=self.spaces)
        engine = self.adapter(backend)
        machine = engine.create(a_run(), TIP_IMAGE)
        marker = os.path.join(backend.space(machine), "guard-space")
        with open(marker, "w") as stream:
            stream.write("otro")
        self.assertFalse(engine.inspect(machine.id).mine)


class CleanupAndReclaim(ColimaCase):
    def test_destroy_removes_data_not_only_machine(self):
        backend = FakeBackend(spaces_root=self.spaces)
        engine = self.adapter(backend)
        machine = engine.create(a_run(), TIP_IMAGE)
        self.assertTrue(engine.destroy(machine).destroyed)
        self.assertIn((machine.id, True), backend.destroyed)
        self.assertTrue(backend.data_absent(machine))
        self.assertFalse(engine.inspect(machine.id).mine)  # el registro quedó limpio

    def test_data_left_keeps_the_debt(self):
        backend = FakeBackend(spaces_root=self.spaces)
        backend.leave_data = True  # el borrado no retiró los datos del contenedor
        engine = self.adapter(backend)
        machine = engine.create(a_run(), TIP_IMAGE)
        self.assertFalse(engine.destroy(machine).destroyed)
        self.assertTrue(engine.inspect(machine.id).mine)  # sigue registrada: la deuda queda

    def test_create_reclaims_its_orphan(self):
        # H1/L93: crear+registrar en una sola operación. Una interrupción entre `create` y el diario
        # de la sesión deja la máquina en el registro; el siguiente `create` la reclama.
        first = FakeBackend(spaces_root=self.spaces)
        machine = self.adapter(first).create(a_run(), TIP_IMAGE)
        second = FakeBackend(spaces_root=self.spaces)  # un proceso nuevo, el mismo disco
        engine = self.adapter(second)
        new = engine.create(a_run(), TIP_IMAGE)
        self.assertIn((machine.id, True), second.destroyed)
        self.assertFalse(engine.inspect(machine.id).mine)

    def test_reclaim_entry_without_vm(self):
        # Un corte entre registrar y crear deja una entrada sin VM; no debe empantanar el sandbox:
        # el siguiente `create` la despeja (no hay VM que borrar) y sigue.
        backend = FakeBackend(spaces_root=self.spaces)
        engine = self.adapter(backend)
        os.makedirs(self.registry, exist_ok=True)
        orphan = "mac-code-guard-" + "a" * 32
        with open(os.path.join(self.registry, orphan), "w") as stream:
            stream.write("f" * 32)
        machine = engine.create(a_run(), TIP_IMAGE)
        self.assertFalse(engine.inspect(orphan).mine)
        self.assertTrue(engine.inspect(machine.id).mine)
        self.assertNotIn((orphan, True), backend.destroyed)  # no se intentó borrar una VM inexistente

    def test_cancel_stops_without_destroying(self):
        backend = FakeBackend(spaces_root=self.spaces)
        engine = self.adapter(backend)
        machine = engine.create(a_run(), TIP_IMAGE)
        engine.cancel(machine)
        self.assertEqual(backend.stopped, [machine.id])
        self.assertNotIn((machine.id, True), backend.destroyed)

    def test_transport_is_exclusive(self):
        backend = FakeBackend(spaces_root=self.spaces)
        engine = self.adapter(backend)
        machine = engine.create(a_run(), TIP_IMAGE)
        self.assertIs(engine.transport(machine), backend.transport_obj)


class ConfigChange(ColimaCase):
    def test_recheck_after_config_change(self):
        backend = FakeBackend(spaces_root=self.spaces)
        engine = self.adapter(backend)
        first = engine.create(a_run(), TIP_IMAGE)
        self.assertTrue(engine.isolate(first, a_gateway()).isolated)
        self.assertTrue(engine.destroy(first).destroyed)

        # Cambia la configuración del motor: la comprobación se repite entera y ahora falla.
        backend.firewall_ok = False
        second = engine.create(a_run(), TIP_IMAGE)
        self.assertFalse(engine.isolate(second, a_gateway()).isolated)
        self.assertTrue(engine.destroy(second).destroyed)

        # Repite con el motor sano de nuevo: vuelve a pasar.
        backend.firewall_ok = True
        third = engine.create(a_run(), TIP_IMAGE)
        self.assertTrue(engine.isolate(third, a_gateway()).isolated)
        self.assertTrue(engine.destroy(third).destroyed)


class NoForeignProfile(ColimaCase):
    def test_no_changes_to_foreign_profiles(self):
        # Del perfil normal (ajeno) no cambia nada, ni al crear ni al destruir.
        backend = FakeBackend(spaces_root=self.spaces)
        backend.created.append(("default", ("colima", "start", "default"), TIP_IMAGE))
        engine = self.adapter(backend)
        machine = engine.create(a_run(), TIP_IMAGE)
        engine.destroy(machine)
        touched = [profile for profile, _, _ in backend.created if profile == "default"]
        self.assertEqual(len(touched), 1)  # solo la entrada inicial, ninguna nueva


if __name__ == "__main__":
    unittest.main()
