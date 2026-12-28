"""La decisión de entregar el sandbox, con la matriz de aceptación: sin red, sin motores, con datos
ficticios.

Solo dobles en memoria y resultados inventados: nada se arranca, nada se mide de verdad y no hay
datos de nadie. Las comprobaciones reales con un motor (pasos 4–5 del plan) no forman parte de estas
pruebas: quedan para la pausa obligatoria con permiso explícito, y sin autorización no se arranca
ningún motor.
"""
import importlib.util
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_sandbox", ROOT / "tools" / "check-sandbox.py")
check_sandbox = importlib.util.module_from_spec(spec)
sys.modules["check_sandbox"] = check_sandbox
spec.loader.exec_module(check_sandbox)

from check_sandbox import (  # noqa: E402
    APPROVED, CHECKS, PENDING, REJECTED, STATE_FAILED, STATE_MISSING, STATE_OK, STATE_SKIPPED,
    STATE_UNMEASURED, Check, Evidence, evaluate, run_real, sample_evidence, verdict,
)


class AbsentEvidence(unittest.TestCase):
    def test_absent_evidence(self):
        # Falta una prueba, no se pudo medir o se saltó el motor: pendiente, no aprobado.
        for state, name in ((STATE_MISSING, "falta la prueba"),
                            (STATE_UNMEASURED, "no se pudo medir"),
                            (STATE_SKIPPED, "se saltó el motor")):
            with self.subTest(estado=name):
                evidence = sample_evidence()._replace(checks=(Check("lectura-publica", state),))
                reasons = evaluate(evidence)
                self.assertTrue(reasons, f"{name} debería dar motivos")
                self.assertEqual(verdict(reasons), PENDING)
                self.assertNotEqual(verdict(reasons), APPROVED)


class RealLeak(unittest.TestCase):
    def test_real_leak(self):
        # Una conexión fuera del proxy: rechazo aunque todas las comprobaciones pasaran (el informe
        # del repositorio saldría bien). La salida no forma parte de las comprobaciones por fase.
        evidence = sample_evidence()._replace(leaks=("ipv4",))
        self.assertTrue(all(check.state == STATE_OK for check in evidence.checks))
        reasons = evaluate(evidence)
        self.assertTrue(reasons)
        self.assertEqual(verdict(reasons), REJECTED)
        self.assertTrue(any(reason.startswith("rechazo:") for reason in reasons))


class CompleteMatrix(unittest.TestCase):
    def test_sample_matrix_is_approved(self):
        # La matriz reproducible, toda verde y sin salidas, no da motivos: aprobado.
        reasons = evaluate(sample_evidence())
        self.assertEqual(reasons, [])
        self.assertEqual(verdict(reasons), APPROVED)

    def test_matrix_covers_every_axis(self):
        # Los ejes que pide el plan: lectura pública, transferencia privada simulada, OSV parcial,
        # instalación solicitada y no solicitada, trampas, atribución, limpieza, aislamiento y
        # cancelación en cada fase.
        names = {check.name for check in sample_evidence().checks}
        for axis in ("aislamiento", "lectura-publica", "transferencia-privada", "osv-parcial",
                     "instalacion-solicitada", "instalacion-no-solicitada", "trampas", "atribucion",
                     "limpieza"):
            self.assertIn(axis, names)
        self.assertEqual(sorted(name for name in names if name.startswith("cancelacion-")),
                         sorted("cancelacion-" + phase for phase in ("fetch", "read", "packages", "install")))


class FailedCheck(unittest.TestCase):
    def test_failed_check_rejects(self):
        evidence = sample_evidence()._replace(checks=(Check("aislamiento", STATE_FAILED),))
        self.assertEqual(verdict(evaluate(evidence)), REJECTED)


class Authorization(unittest.TestCase):
    def test_run_real_refuses_without_authorization(self):
        # Sin autorización explícita no se arranca ningún motor.
        with self.assertRaises(RuntimeError):
            run_real(authorized=False)

    def test_run_real_still_awaits_the_pause(self):
        # Aun con autorización, las comprobaciones reales esperan la pausa (pasos 4–5).
        with self.assertRaises(NotImplementedError):
            run_real(authorized=True)


class Guardrail(unittest.TestCase):
    def test_unknown_leak_label_still_rejects_without_echoing_it(self):
        # Un rótulo fuera del vocabulario cerrado también es rechazo, y no se repite (nunca se
        # escribe un dominio ni un dato ajeno en un motivo).
        evidence = sample_evidence()._replace(leaks=("algo-ajeno",))
        reasons = evaluate(evidence)
        self.assertEqual(verdict(reasons), REJECTED)
        self.assertFalse(any("algo-ajeno" in reason for reason in reasons))


class EmptyOrIncompleteMatrix(unittest.TestCase):
    def test_empty_evidence_is_pending(self):
        # Una matriz sin comprobaciones es «falta la prueba» para todas: pendiente, no aprobado.
        reasons = evaluate(Evidence(engine="x", checks=()))
        self.assertTrue(reasons)
        self.assertEqual(verdict(reasons), PENDING)
        self.assertNotEqual(verdict(reasons), APPROVED)

    def test_unknown_check_name_is_pending(self):
        # Un nombre fuera de CHECKS no se aprueba y no se repite en el motivo (nunca un dato ajeno).
        evidence = Evidence(engine="x", checks=(Check("no-existe", STATE_OK),))
        reasons = evaluate(evidence)
        self.assertEqual(verdict(reasons), PENDING)
        self.assertFalse(any("no-existe" in reason for reason in reasons))

    def test_duplicate_check_name_is_pending(self):
        # Una comprobación repetida deja la matriz incompleta: pendiente, no aprobado.
        evidence = Evidence(engine="x", checks=(Check("aislamiento", STATE_OK),
                                                Check("aislamiento", STATE_OK)))
        reasons = evaluate(evidence)
        self.assertEqual(verdict(reasons), PENDING)


if __name__ == "__main__":
    unittest.main()
