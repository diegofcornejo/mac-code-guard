"""El adaptador de Colima y la comprobación de aislamiento, con un doble en memoria.

Todo simulado: sin red, sin DNS, sin motores reales, sin instalar ni arrancar nada, sin ejecutar nada.
Se comprueba que el perfil es privado (nunca se toca el de la persona), que las órdenes copian el
experimento del 25/12, que el aislamiento se demuestra antes de exponer datos y se vuelve a comprobar
si cambia la configuración, y que la retirada borra los datos y no solo la máquina.
"""
import io
import os
import shutil
import sys
import tarfile
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/repos"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import proxy
from engine import Capabilities, Machine, Proof, Receipt
from guest.isolation import Probes, Result, verify_isolation
from image import Image
from protocol import Run

import colima
from colima import (
    CREATE_FLAGS, CLI, Colima, INSTALL_MEMORY_GB, READ_MEMORY_GB, Resources, Unusable, firewall_rules)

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
        self._proxy_port = 0

    def _gateway(self, machine):
        return None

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
        self.assertTrue(machine.id.startswith("mcg-"))
        self.assertNotEqual(machine.id, "default")
        # El perfil de la persona no se volvió a crear ni se cambió.
        self.assertTrue(all(profile != "default" for profile, _, _ in backend.created[1:]))

    def test_flags_match_experiment(self):
        # Las órdenes exactas del experimento del 25/12 (motores.md), con la memoria de lectura.
        profile = "mcg-prueba"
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
        backend = FakeBackend(resources=Resources(256, 50, 32768), spaces_root=self.spaces)
        with self.assertRaises(Unusable):
            self.adapter(backend).create(a_run(), TIP_IMAGE)

    def test_install_quarter_of_mac_refused(self):
        # 4 GB no caben en un cuarto de una Mac de 8 GB: no comienza esa fase.
        backend = FakeBackend(resources=Resources(8192, 50, 8192), spaces_root=self.spaces)
        with self.assertRaises(Unusable):
            self.adapter(backend).create(a_run(install=True), TIP_IMAGE)

    def test_install_allows_less_than_the_whole_vm_free(self):
        backend = FakeBackend(resources=Resources(1024, 50, 16384), spaces_root=self.spaces)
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
        bad = "mcg-" + "g" * 16  # no es un perfil del guard (no hex)
        with open(os.path.join(self.registry, bad), "w") as stream:
            stream.write("f" * 32)
        for name in ("../../etc/passwd", "mcg-../x", bad, "mcg-" + "a" * 15,
                     "mac-code-guard-" + "a" * 32):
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
        orphan = "mcg-" + "a" * 16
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

    def test_profile_name_fits_the_lima_socket(self):
        # Lima guarda sus sockets dentro de ~/.colima/_lima/colima-<perfil>/; el nombre tiene que
        # caber en UNIX_PATH_MAX=104 incluso con un nombre de persona largo.
        machine = self.adapter().create(a_run(), TIP_IMAGE)
        user = "/Users/" + "a" * 28
        path = os.path.join(user, ".colima", "_lima", "colima-" + machine.id, "ssh.sock.1234567890123456")
        self.assertLess(len(path), 104)


class Preparation(unittest.TestCase):
    def test_prepare_reuses_the_same_reference_when_the_lists_change(self):
        import domains

        class Backend:
            _reference = "mac-code-guard-sandbox:1.1.0"

            def __init__(self):
                self.ready = set()
                self.built = []

            def image_ready(self, reference):
                return reference in self.ready

            def build_image(self, context):
                self.built.append(self._reference)
                self.ready.add(self._reference)
                return True

        folder = tempfile.mkdtemp(prefix="mcg-lists-")
        self.addCleanup(shutil.rmtree, folder, True)
        (Path(folder) / "known.txt").write_text("uno.example\n", "utf-8")
        previous = domains.OVERLAY
        domains.OVERLAY = folder
        self.addCleanup(setattr, domains, "OVERLAY", previous)
        backend = Backend()
        registry = tempfile.mkdtemp(prefix="mcg-reg-")
        self.addCleanup(shutil.rmtree, registry, True)
        engine = Colima(backend, registry)
        said = []
        self.assertTrue(engine.prepare(said.append))
        self.assertEqual(backend.built, ["mac-code-guard-sandbox:1.1.0"])
        self.assertEqual(len(said), 2)
        self.assertIn("No se encontró la imagen del sandbox", said[0])
        self.assertIn("Imagen del sandbox lista", said[1])
        self.assertTrue(engine.prepare(said.append))
        self.assertEqual((len(backend.built), len(said)), (1, 2))
        (Path(folder) / "known.txt").write_text("dos.example\n", "utf-8")
        self.assertTrue(engine.prepare(said.append))
        self.assertEqual(len(backend.built), 1)
        self.assertEqual(Colima.NAME, "Colima")

    def test_prepare_without_a_reference_does_nothing(self):
        class Backend:
            _reference = ""

            def image_ready(self, reference):
                return False

            def build_image(self, context):
                raise AssertionError("no debía construir")

        registry = tempfile.mkdtemp(prefix="mcg-reg-")
        self.addCleanup(shutil.rmtree, registry, True)
        self.assertFalse(Colima(Backend(), registry).prepare())


class RealBackend(unittest.TestCase):
    """El `CLI` de verdad, con las órdenes interceptadas: sin Colima, sin red, sin ejecutar nada."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.profile = "mcg-" + "a" * 16
        self.cli = CLI("mac-code-guard-sandbox:1.1.0", proxy_port=47831,
                       colima_path="/nonexistent/colima", cache=os.path.join(self.root, "image.tar"))

    def test_private_cache_uses_the_fixed_reference_and_respects_the_passed_path(self):
        with mock.patch.dict(os.environ, {"HOME": self.root}):
            cli = CLI("mac-code-guard-sandbox:1.1.0", colima_path="/nonexistent/colima")
            self.assertEqual(cli._cache, colima.cache_path("mac-code-guard-sandbox:1.1.0"))
        self.assertEqual(self.cli._cache, os.path.join(self.root, "image.tar"))

    def test_build_image_deletes_the_build_profile_when_cancelled(self):
        context = tempfile.mkdtemp(prefix="mcg-build-")
        self.addCleanup(shutil.rmtree, context, True)
        recipe = Path(context) / colima.CONTAINERFILE
        recipe.parent.mkdir(parents=True, exist_ok=True)
        recipe.write_text("FROM debian\n", "utf-8")
        calls = []

        def fake_run(words, **kwargs):
            calls.append(list(words))
            if "start" in words:
                raise KeyboardInterrupt
            return 0, "", ""

        with mock.patch.object(colima, "_run", side_effect=fake_run):
            with self.assertRaises(KeyboardInterrupt):
                self.cli.build_image(context)
        self.assertTrue(any("delete" in words and words[2].startswith("mcg-build-") for words in calls))

    def build(self, reference, code=0):
        """Arma la imagen con las órdenes interceptadas, en una caché con una copia anterior y dos archivos ajenos."""
        context = tempfile.mkdtemp(prefix="mcg-build-")
        self.addCleanup(shutil.rmtree, context, True)
        recipe = Path(context) / colima.CONTAINERFILE
        recipe.parent.mkdir(parents=True, exist_ok=True)
        recipe.write_text("FROM debian\n", "utf-8")
        folder = Path(self.root) / "cache"
        folder.mkdir()
        for name in ("mac-code-guard-sandbox_1.1.0.tar", "mac-code-guard-sandbox_prueba.tar", "otra.tar"):
            (folder / name).write_bytes(b"vieja")
        cache = str(folder / os.path.basename(colima.cache_path(reference)))
        cli = CLI(reference, colima_path="/nonexistent/colima", cache=cache)

        def save(words, path, timeout=0):
            Path(path).write_bytes(b"nueva")
            return code, "", ""

        with mock.patch.object(colima, "_run", return_value=(0, "", "")), \
             mock.patch.object(colima, "_run_file", return_value=(0, "", "")), \
             mock.patch.object(colima, "_run_to_file", side_effect=save), \
             mock.patch.object(colima, "_valid_image_tar", return_value=True):
            built = cli.build_image(context)
        return built, sorted(one.name for one in folder.iterdir())

    def test_a_new_image_replaces_the_previous_copy_of_the_guard(self):
        built, names = self.build("mac-code-guard-sandbox:" + "a" * 12)
        self.assertTrue(built)
        self.assertEqual(names, ["mac-code-guard-sandbox_" + "a" * 12 + ".tar", "mac-code-guard-sandbox_prueba.tar",
                                 "otra.tar"])

    def test_if_the_build_fails_the_previous_copy_stays(self):
        built, names = self.build("mac-code-guard-sandbox:" + "a" * 12, code=1)
        self.assertFalse(built)
        self.assertIn("mac-code-guard-sandbox_1.1.0.tar", names)

    def test_an_image_chosen_by_hand_does_not_delete_any_copy(self):
        built, names = self.build("mcg-sandbox:test")
        self.assertTrue(built)
        self.assertIn("mac-code-guard-sandbox_1.1.0.tar", names)

    def test_version_comes_from_colima(self):
        with mock.patch.object(colima, "_run",
                               return_value=(0, "colima version 0.10.3\ngit commit: abc\n", "")):
            self.assertEqual(self.cli.version(), "0.10.3")
        with mock.patch.object(colima, "_run", return_value=(-1, "", "")):
            self.assertEqual(self.cli.version(), "")

    def test_firewall_rules_match_the_experiment(self):
        rules = firewall_rules("192.168.5.2", 47831)
        self.assertIn("type filter hook forward priority -10; policy accept;", rules)
        self.assertIn("type filter hook input priority -10; policy accept;", rules)
        self.assertIn('iifname "nerdctl0" ip daddr 192.168.5.2 tcp dport 47831 accept', rules)
        self.assertEqual(rules.count('iifname "nerdctl0" counter drop'), 2)
        self.assertIn("delete table inet mcg", rules)

    def test_apply_firewall_runs_nft_inside_the_vm(self):
        calls = []

        def fake_run(words, **kwargs):
            calls.append((list(words), kwargs))
            if "route" in words:
                return 0, "default via 192.168.5.2 dev eth0 proto dhcp\n", ""
            return 0, "", ""

        with mock.patch.object(colima, "_run", side_effect=fake_run):
            self.assertTrue(self.cli.apply_firewall(Machine(self.profile)))
        nft = [one for one in calls if "nft" in one[0]]
        self.assertEqual(len(nft), 1)
        words, kwargs = nft[0]
        self.assertEqual(words, ["/nonexistent/colima", "ssh", "-p", self.profile, "--",
                                 "sudo", "-n", "nft", "-f", "-"])
        self.assertIn(b'ip daddr 192.168.5.2 tcp dport 47831 accept', kwargs["input"])

    def test_apply_firewall_refuses_without_a_gateway_or_port(self):
        with mock.patch.object(colima, "_run", return_value=(0, "default via no-es-ip dev eth0\n", "")) as run:
            self.assertFalse(self.cli.apply_firewall(Machine(self.profile)))
        self.assertFalse(any("nft" in str(call) for call in run.call_args_list))
        with mock.patch.object(colima, "_run") as run:
            other = CLI("imagen", proxy_port=0, colima_path="/nonexistent/colima")
            self.assertFalse(other.apply_firewall(Machine(self.profile)))
        run.assert_not_called()

    def test_foreign_profiles_are_never_touched(self):
        with mock.patch.object(colima, "_run") as run:
            for name in ("default", "ajeno", "mac-code-guard-" + "a" * 32, "mcg-" + "a" * 15,
                         "mcg-build-xyz"):
                self.assertFalse(self.cli.destroy(Machine(name), with_data=True).destroyed)
                self.cli.stop(Machine(name))
                self.assertFalse(self.cli.apply_firewall(Machine(name)))
                self.assertIsNone(self.cli._gateway(name))
                self.assertEqual(self.cli._cli("exec", "--user", "0", "-i", name, "sh"), (-1, "", ""))
            self.assertFalse(self.cli.space(Machine("default")))
        run.assert_not_called()

    def test_destroy_removes_the_profile_with_its_data(self):
        with mock.patch.object(colima, "_run", return_value=(0, "", "")) as run:
            self.assertTrue(self.cli.destroy(Machine(self.profile), with_data=True).destroyed)
        self.assertEqual(run.call_args_list[0].args[0], [
            "/nonexistent/colima", "delete", self.profile, "--force", "--data"])

    def test_exec_translates_to_nerdctl_inside_the_vm(self):
        calls = []

        def fake_run(words, **kwargs):
            calls.append((list(words), kwargs))
            return 0, "ok\n", ""

        with mock.patch.object(colima, "_run", side_effect=fake_run):
            code, out, _ = self.cli._cli(
                "exec", "--user", "1000:1000", "-e", "HOME=/tmp", "-i", self.profile,
                "git", "ls-remote", "https://example.com/a.git")
        self.assertEqual((code, out), (0, "ok\n"))
        words, kwargs = calls[0]
        self.assertEqual(words, [
            "/nonexistent/colima", "ssh", "-p", self.profile, "--", "sudo", "-n", "nerdctl", "exec",
            "--user", "1000:1000", "-e", "HOME=/tmp", "-i", self.profile,
            "git", "ls-remote", "https://example.com/a.git"])
        self.assertIsNone(kwargs["input"])

    def test_exec_refuses_bad_user_and_unknown_flags(self):
        with mock.patch.object(colima, "_run") as run:
            self.assertEqual(self.cli._cli("exec", "--user", "0;rm", "-i", self.profile, "sh"), (-1, "", ""))
            self.assertEqual(self.cli._cli("exec", "--user", "0", "--raro", self.profile, "sh"), (-1, "", ""))
            self.assertEqual(self.cli._cli("exec", "--user", "0", self.profile), (-1, "", ""))
        run.assert_not_called()

    def test_exists_and_data_absent_read_the_profile_paths(self):
        with mock.patch.dict(os.environ, {"HOME": self.root}):
            with mock.patch.object(colima, "_run", return_value=(0, '{"name":"default"}\n', "")):
                self.assertFalse(self.cli.exists(Machine(self.profile)))
                self.assertTrue(self.cli.data_absent(Machine(self.profile)))
            os.makedirs(os.path.join(self.root, ".colima", self.profile))
            with mock.patch.object(colima, "_run", return_value=(0, "", "")):
                self.assertFalse(self.cli.data_absent(Machine(self.profile)))
            with mock.patch.object(colima, "_run", return_value=(0, '{"name":"%s"}\n' % self.profile, "")):
                self.assertTrue(self.cli.exists(Machine(self.profile)))

    def test_image_tar_must_have_image_shape(self):
        good = os.path.join(self.root, "good.tar")
        with tarfile.open(good, "w") as archive:
            for name, data in (("index.json", b"{}"), ("blobs/sha256/abc", b"x")):
                info = tarfile.TarInfo(name)
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
        self.assertTrue(colima._valid_image_tar(good))
        bad = os.path.join(self.root, "bad.tar")
        with open(bad, "wb") as stream:
            stream.write(b"no es un tar")
        self.assertFalse(colima._valid_image_tar(bad))
        self.assertFalse(colima._valid_image_tar(os.path.join(self.root, "falta.tar")))

    def test_bridge_reuses_the_guest_with_the_same_image(self):
        backend = FakeBackend(spaces_root=os.path.join(self.root, "spaces"))
        engine = Colima(backend, os.path.join(self.root, "registry"))
        machine = engine.create(a_run(), TIP_IMAGE)
        guest = engine.bridge(machine, TIP_IMAGE)
        self.assertEqual(guest.image, TIP_IMAGE)
        self.assertTrue(callable(guest.read) and callable(guest.observe))


class Selection(unittest.TestCase):
    def test_colima_is_used_when_apple_container_is_not_usable(self):
        import analyze
        with mock.patch.dict(os.environ, {"MACGUARD_TEST_ROOT": ""}), \
             mock.patch.object(analyze.apple_container, "CLI"), \
             mock.patch.object(analyze.apple_container, "AppleContainer") as apple, \
             mock.patch.object(analyze, "colima") as fallback:
            apple.return_value.probe.side_effect = Unusable("no está")
            engine = analyze._select_engine(47831, {})
        self.assertIs(engine, fallback.Colima.return_value)
        fallback.CLI.assert_called_once()
        fallback.Colima.return_value.probe.assert_called_once()

    def test_no_engine_when_neither_is_usable(self):
        import analyze
        with mock.patch.dict(os.environ, {"MACGUARD_TEST_ROOT": ""}), \
             mock.patch.object(analyze.apple_container, "CLI"), \
             mock.patch.object(analyze.apple_container, "AppleContainer") as apple, \
             mock.patch.object(analyze, "colima") as fallback:
            apple.return_value.probe.side_effect = Unusable("no está")
            fallback.Colima.return_value.probe.side_effect = Unusable("tampoco")
            self.assertIsNone(analyze._select_engine(47831, {}))

    def test_window_state_chooses_colima_with_its_image(self):
        import sandbox_info
        unavailable = {"installed": False, "version": "", "usable": False, "imageReady": False}
        ready = {"installed": True, "version": "0.10.3", "usable": True, "imageReady": True}
        with mock.patch.dict(os.environ, {"MACGUARD_TEST_ROOT": ""}), \
             mock.patch.object(sandbox_info, "preference", return_value=""), \
             mock.patch.object(sandbox_info, "_apple", return_value=unavailable), \
             mock.patch.object(sandbox_info, "_colima", return_value=ready), \
             mock.patch.object(sandbox_info, "_find", return_value=""), \
             mock.patch.object(sandbox_info.clone_guard, "enabled", return_value=False), \
             mock.patch.object(sandbox_info.clone_guard, "owners", return_value=[]), \
             mock.patch.object(sandbox_info.agent_hooks, "status", return_value=[]):
            state = sandbox_info.state()
        self.assertEqual(state["chosen"], "colima")
        self.assertTrue(state["imageReady"])
        row = next(one for one in state["engines"] if one["id"] == "colima")
        self.assertEqual((row["installed"], row["usable"], row["imageReady"]), (True, True, True))

    def test_window_state_respects_the_chosen_engine(self):
        import sandbox_info
        apple = {"installed": True, "version": "1.8.0", "usable": True, "imageReady": False}
        colima = {"installed": True, "version": "0.10.3", "usable": True, "imageReady": True}
        with mock.patch.dict(os.environ, {"MACGUARD_TEST_ROOT": ""}), \
             mock.patch.object(sandbox_info, "preference", return_value="colima"), \
             mock.patch.object(sandbox_info, "_apple", return_value=apple), \
             mock.patch.object(sandbox_info, "_colima", return_value=colima), \
             mock.patch.object(sandbox_info, "_find", return_value=""), \
             mock.patch.object(sandbox_info.clone_guard, "enabled", return_value=False), \
             mock.patch.object(sandbox_info.clone_guard, "owners", return_value=[]), \
             mock.patch.object(sandbox_info.agent_hooks, "status", return_value=[]):
            state = sandbox_info.state()
        self.assertEqual(state["chosen"], "colima")
        self.assertTrue(state["imageReady"])

    def test_engine_preference_is_saved_only_for_known_engines(self):
        import tempfile
        import sandbox_info
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {"HOME": folder}):
            self.assertTrue(sandbox_info.set_preference("colima"))
            self.assertEqual(sandbox_info.preference(), "colima")
            self.assertTrue(sandbox_info.set_preference("appleContainer"))
            self.assertEqual(sandbox_info.preference(), "appleContainer")
            self.assertFalse(sandbox_info.set_preference("podman"))
            self.assertEqual(sandbox_info.preference(), "appleContainer")


if __name__ == "__main__":
    unittest.main()
