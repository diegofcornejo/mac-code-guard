"""La sesión y su recuperación, con un motor simulado: exclusión, propiedad y limpieza.

Todo con el doble de la tarea 8 (`sandbox_fake.FakeEngine`) y una reserva en una carpeta temporal
aislada: sin red, sin DNS, sin motores reales, sin ejecutar nada. Se comprueba que un segundo proceso
no empieza, que al recuperar solo se retira lo propio (nunca un nombre ajeno, un enlace ni una
identidad que no coincide), y que la limpieza es idempotente y conserva la deuda si la retirada no se
confirma.
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/repos"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import sandbox_fake as fake
from address import understand
from analysis import Request, analyze
from engine import Receipt
from protocol import Run

import session
from session import Busy, Session, begin, recover


def a_run():
    return Run("sandbox", 0.0, {"read_bytes": 1}, lambda: False)


class SessionCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def _lock(self):
        return os.path.join(self.root, session.LOCK_NAME)

    def _write_state(self, machine):
        os.makedirs(self._lock(), exist_ok=True)
        with open(os.path.join(self._lock(), session.STATE_NAME), "w") as stream:
            json.dump({"v": 1, "run": "análisis-1", "machine": machine}, stream)


class Exclusion(SessionCase):
    def test_second_process_is_refused(self):
        first = begin(a_run(), fake.FakeEngine(), reserve=self.root)
        with self.assertRaises(Busy):
            begin(a_run(), fake.FakeEngine(), reserve=self.root)
        first.close()

    def test_after_close_a_new_analysis_starts(self):
        first = begin(a_run(), fake.FakeEngine(), reserve=self.root)
        first.close()
        second = begin(a_run(), fake.FakeEngine(), reserve=self.root)
        self.assertIsInstance(second, Session)
        second.close()
        self.assertFalse(os.path.exists(self._lock()))


class Recovery(SessionCase):
    def test_crash_matrix(self):
        # Cada punto de interrupción deja la reserva en uno de dos estados: sin máquina (antes de
        # crear la VM) o con máquina (después de crear, abrir el proxy, transferir datos, instalar o
        # borrar). El siguiente inicio recupera solo lo propio.
        # Antes de crear la VM: la reserva existe sin máquina; se libera y no se destruye nada.
        self._write_state(machine="")
        engine = fake.FakeEngine()
        self.assertTrue(recover(engine, reserve=self.root).destroyed)
        self.assertNotIn("destroy", engine.names())
        self.assertFalse(os.path.exists(self._lock()))

        # Después de crear la VM (y tras abrir el proxy, transferir, instalar o borrar: el estado
        # en disco es el mismo: la máquina registrada). Se acredita y se destruye.
        engine = fake.FakeEngine()
        begin(a_run(), engine, reserve=self.root)  # se abandona, como un apagado a mitad
        self.assertTrue(recover(engine, reserve=self.root).destroyed)
        self.assertEqual(engine.names().count("destroy"), 1)
        self.assertFalse(os.path.exists(self._lock()))

    def test_clean_start_is_noop(self):
        engine = fake.FakeEngine()
        self.assertTrue(recover(engine, reserve=self.root).destroyed)
        self.assertFalse(engine.names())

    def test_ownership_is_proven_before_destroy(self):
        engine = fake.FakeEngine()
        begin(a_run(), engine, reserve=self.root)
        recover(engine, reserve=self.root)
        # inspect precede a destroy: la identidad se acredita antes de retirar.
        self.assertLess(engine.names().index("inspect"), engine.names().index("destroy"))


class ForgedJournal(SessionCase):
    def test_foreign_machine_is_not_removed(self):
        # El diario nombra una máquina ajena: cero borrados y el análisis se detiene (Receipt False).
        self._write_state(machine="máquina-ajena")
        engine = fake.FakeEngine()
        receipt = recover(engine, reserve=self.root)
        self.assertFalse(receipt.destroyed)
        self.assertNotIn("destroy", engine.names())
        self.assertTrue(os.path.exists(self._lock()))  # la deuda queda para la revisión manual

    def test_prefix_is_not_enough(self):
        # Una identidad que solo comparte prefijo no se retira: no basta con que empiece igual.
        engine = fake.FakeEngine()
        begin(a_run(), engine, reserve=self.root)  # crea "máquina-de-prueba"
        # Se forja el diario con un nombre que empieza igual pero no es la identidad exacta.
        with open(os.path.join(self._lock(), session.STATE_NAME), "w") as stream:
            json.dump({"v": 1, "run": "análisis-1", "machine": "máquina-de-prueba-falsa"}, stream)
        self.assertFalse(recover(engine, reserve=self.root).destroyed)
        self.assertNotIn("destroy", engine.names())

    def test_journal_path_is_never_used_as_a_path(self):
        # Un nombre que es una ruta no hace que se borre nada de esa ruta: el diario es un dato,
        # nunca una orden. Solo se pasa a `inspect`.
        precious = os.path.join(self.root, "precious.txt")
        with open(precious, "w") as stream:
            stream.write("no tocar")
        self._write_state(machine="precious.txt")
        engine = fake.FakeEngine()
        self.assertFalse(recover(engine, reserve=self.root).destroyed)
        self.assertNotIn("destroy", engine.names())
        with open(precious) as stream:
            self.assertEqual(stream.read(), "no tocar")

    def test_corrupt_journal_stops(self):
        os.makedirs(self._lock(), exist_ok=True)
        with open(os.path.join(self._lock(), session.STATE_NAME), "w") as stream:
            stream.write("esto no es un diario válido")
        engine = fake.FakeEngine()
        self.assertFalse(recover(engine, reserve=self.root).destroyed)
        self.assertNotIn("destroy", engine.names())


class Cleanup(SessionCase):
    def test_close_destroys_and_releases(self):
        engine = fake.FakeEngine()
        s = begin(a_run(), engine, reserve=self.root)
        receipt = s.close()
        self.assertTrue(receipt.destroyed)
        self.assertFalse(os.path.exists(self._lock()))
        self.assertIn("destroy", engine.names())

    def test_close_is_idempotent(self):
        engine = fake.FakeEngine()
        s = begin(a_run(), engine, reserve=self.root)
        s.close()
        s.close()
        self.assertEqual(engine.names().count("destroy"), 1)

    def test_cancel_runs_before_destroy(self):
        run = Run("sandbox", 0.0, {"read_bytes": 1}, lambda: True)  # cancelado
        engine = fake.FakeEngine()
        s = begin(run, engine, reserve=self.root)
        s.close()
        self.assertLess(engine.names().index("cancel"), engine.names().index("destroy"))

    def test_delete_failure_keeps_the_debt(self):
        engine = fake.FakeEngine()
        engine.receipt = Receipt(False)  # el borrado no se confirma
        s = begin(a_run(), engine, reserve=self.root)
        self.assertFalse(s.close().destroyed)
        self.assertTrue(os.path.exists(self._lock()))  # la deuda queda

    def test_retry_after_delete_failure(self):
        engine = fake.FakeEngine()
        engine.receipt = Receipt(False)
        begin(a_run(), engine, reserve=self.root).close()
        engine.receipt = Receipt(True)  # ahora el borrado sí se confirma
        self.assertTrue(recover(engine, reserve=self.root).destroyed)
        self.assertFalse(os.path.exists(self._lock()))


class AnalyzeConnection(SessionCase):
    def test_analysis_refuses_to_start_on_unverified_leftover(self):
        # La reserva por defecto quedó con una máquina ajena: analyze la recupera, no la acredita y
        # no empieza otro análisis.
        default_root = os.path.join(tempfile.gettempdir(), session.RESERVE_DIR)
        lock = os.path.join(default_root, session.LOCK_NAME)
        try:
            os.makedirs(lock, exist_ok=True)
            with open(os.path.join(lock, session.STATE_NAME), "w") as stream:
                json.dump({"v": 1, "run": "análisis-viejo", "machine": "máquina-ajena"}, stream)
            _, _, svc = fake.services()
            report = analyze(Request(understand("github.com/a/b"), False), svc)
            self.assertTrue(any("revísala a mano" in m for m in report.missing))
            self.assertFalse(report.phases["fetch"])
        finally:
            shutil.rmtree(default_root, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
