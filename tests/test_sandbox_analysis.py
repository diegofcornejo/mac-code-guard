"""El análisis coordinado con un motor simulado: orden de fases, aislamiento, alertas y límites.

Todo con dobles en memoria (`sandbox_fake.py`): sin red, sin DNS, sin motores, gestores ni paquetes
reales, sin ejecutar nada del repositorio. Se comprueba que el orden es fijo, que sin aislamiento no
se descarga nada, que una alerta de la lectura no se puede quitar, y que lo que falta nunca sale como
«No se encontró nada sospechoso».
"""
import sys
import time
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/repos"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import advisories
import analysis
import proxy
import sandbox_fake as fake
from address import understand
from analysis import Request, analyze
from domains import Place
from findings import conclude
from guest.packages import Code, Entry, Inventory
from guest.watch import Batch as WatchBatch, Event
from reader import Raw

ADDRESS = understand("github.com/a/b")
JS = Inventory((Entry("npm", "paquete", "1.0.0", True, "registry", "package.json", ()),), ())
ALERT = Raw("runs_download", "setup.sh", 3, "", "")


def trap_events():
    """Una instalación que leyó una trampa: ALERTA por sí sola, sin red."""
    return (Event("spawn", seq=1, proc=1, program="npm"),
            Event("access", seq=2, proc=1, path="~/.ssh/id_ed25519", mode="read"),
            Event("exit", seq=3, proc=1))


def clean_install():
    return WatchBatch((), (1, 1), True, (), ())


class PhaseOrder(unittest.TestCase):
    def test_phase_order(self):
        engine, session, svc = fake.services()
        report = analyze(Request(ADDRESS, False), svc)
        self.assertEqual(engine.names(), ["probe", "create", "isolate", "transport", "destroy"])
        self.assertEqual(session.names(), ["read", "inventory", "collect"])
        self.assertEqual(svc.progress.calls, ["comprobación", "descarga", "lectura", "paquetes", "limpieza"])
        self.assertTrue(report.phases["fetch"])
        self.assertTrue(report.phases["read"])
        self.assertTrue(report.phases["packages"])
        self.assertNotIn("install", report.phases)
        self.assertEqual(report.commit, fake.TIP)
        self.assertEqual(report.branch, "main")
        self.assertEqual(report.address, ADDRESS.https)

    def test_reader_before_lists(self):
        _, session, svc = fake.services()
        analyze(Request(ADDRESS, False), svc)
        self.assertLess(session.names().index("read"), session.names().index("inventory"))
        self.assertLess(session.names().index("inventory"), session.names().index("collect"))


class Isolation(unittest.TestCase):
    def test_no_isolation_no_download(self):
        engine = fake.FakeEngine()
        engine.proof = fake.Proof(False)
        engine, session, svc = fake.services(engine=engine)
        report = analyze(Request(ADDRESS, False), svc)
        self.assertEqual(engine.names(), ["probe", "create", "isolate", "destroy"])
        self.assertFalse(session.names())
        self.assertIn("No se pudo demostrar el aislamiento", report.missing[0])
        self.assertFalse(report.phases["fetch"])


class Alerts(unittest.TestCase):
    def test_install_cannot_replace_alert(self):
        session = fake.FakeSession(raws=(ALERT,), inventory=JS, observe_batch=clean_install())
        _, session, svc = fake.services(session=session)
        report = analyze(Request(ADDRESS, True), svc)
        self.assertEqual(conclude(report.found, report.missing), "no")
        self.assertTrue(any(f.code == "runs_download" for f in report.found))

    def test_install_adds_own_findings(self):
        session = fake.FakeSession(inventory=JS, observe_batch=WatchBatch(trap_events(), (1, 1), True, (), ()))
        _, session, svc = fake.services(session=session)
        report = analyze(Request(ADDRESS, True), svc)
        self.assertEqual(conclude(report.found, report.missing), "no")
        self.assertTrue(any(f.code == "trap_read" for f in report.found))

    def test_incomplete_read_preserves_alert(self):
        session = fake.FakeSession(raws=(ALERT,), read_missing=("No se terminó de leer el repositorio.",))
        _, session, svc = fake.services(session=session)
        report = analyze(Request(ADDRESS, False), svc)
        self.assertEqual(conclude(report.found, report.missing), "no")
        self.assertIn("No se terminó de leer el repositorio.", report.missing)

    def test_error_after_alert(self):
        session = fake.FakeSession(raws=(ALERT,), adv_batch=advisories.Batch((), (), (), False))
        _, session, svc = fake.services(session=session)
        report = analyze(Request(ADDRESS, False), svc)
        self.assertEqual(conclude(report.found, report.missing), "no")
        self.assertTrue(any(f.code == "runs_download" for f in report.found))

    def test_packages_exception_preserves_alert(self):
        class Exploding(fake.FakeSession):
            def collect(self, inventory, run, code=True):
                raise RuntimeError("boom")

        session = Exploding(raws=(ALERT,))
        _, session, svc = fake.services(session=session)
        report = analyze(Request(ADDRESS, False), svc)
        self.assertEqual(conclude(report.found, report.missing), "no")
        self.assertTrue(any(f.code == "runs_download" for f in report.found))
        self.assertIn("El análisis no terminó.", report.missing)


class Capabilities(unittest.TestCase):
    def test_read_only_engine_explains(self):
        engine = fake.FakeEngine(fake.Capabilities(False))
        _, session, svc = fake.services(engine=engine)
        report = analyze(Request(ADDRESS, True), svc)
        self.assertFalse(report.installed)
        self.assertTrue(any(f.code == "install_unavailable" for f in report.found))
        self.assertNotIn("install", report.phases)
        self.assertFalse(any("instalación vigilada" in m for m in report.missing))


class Install(unittest.TestCase):
    def test_no_javascript(self):
        session = fake.FakeSession(inventory=Inventory((), ()))
        _, session, svc = fake.services(session=session)
        report = analyze(Request(ADDRESS, True), svc)
        self.assertFalse(report.installed)
        self.assertTrue(any(f.code == "install_not_applicable" for f in report.found))
        self.assertNotIn("install", report.phases)

    def test_installed_delta_unknown(self):
        session = fake.FakeSession(inventory=JS, observe_batch=clean_install())
        session.installed = lambda run: None
        _, session, svc = fake.services(session=session)
        report = analyze(Request(ADDRESS, True), svc)
        self.assertIn("No se pudo comparar lo instalado", " ".join(report.missing))

    def test_no_fin_reliable_blocks_install(self):
        # una lectura cortada (sin fin fiable) no autoriza la instalación
        session = fake.FakeSession(inventory=JS, read_missing=("No se terminó de leer el repositorio.",),
                                   observe_batch=clean_install())
        _, session, svc = fake.services(session=session)
        report = analyze(Request(ADDRESS, True), svc)
        self.assertFalse(report.installed)
        self.assertIn("No se terminó de leer el repositorio.", report.missing)

    def test_install_keeps_package_coverage(self):
        # coverage sigue siendo paquetes comprobados/total, no raíces instaladas/previstas
        session = fake.FakeSession(inventory=JS, observe_batch=clean_install())
        _, _, svc = fake.services(session=session)
        report = analyze(Request(ADDRESS, True), svc)
        self.assertEqual(report.coverage, (0, 1))

    def test_delta_domains_are_consulted(self):
        entry = Entry("npm", "paquete-nuevo", "2.0.0", True, "registry", "package.json", ())
        code = advisories.Code(entry, (Place("ficticio-delta-123.com", 1, True),), True)
        delta_batch = advisories.Batch((), (), (code,), True)
        delta = Inventory((entry,), ())
        session = fake.FakeSession(inventory=JS, observe_batch=clean_install(), installed=delta)

        def collect(inventory, run, code=True):
            if inventory.entries and inventory.entries[0].name == "paquete-nuevo":
                return delta_batch
            return advisories.Batch((), (), (), True)

        session.collect = collect
        _, _, svc = fake.services(session=session)
        seen = []

        def spy_check(seen_seq, *args, **kwargs):
            seen.extend(one.name for one in seen_seq)
            return [], []

        with patch("analysis.domain_checks.check", side_effect=spy_check):
            analyze(Request(ADDRESS, True, True), svc)
        self.assertIn("ficticio-delta-123.com", seen)


class Errors(unittest.TestCase):
    def test_no_engine(self):
        _, _, svc = fake.services()
        report = analyze(Request(ADDRESS, False), svc._replace(engine=None))
        self.assertIn("No hay un motor disponible", report.missing[0])

    def test_probe_incompatible(self):
        engine = fake.FakeEngine()
        engine.capabilities = object()
        engine, session, svc = fake.services(engine=engine)
        report = analyze(Request(ADDRESS, False), svc)
        self.assertIn("El motor no indicó qué permite", report.missing[0])
        self.assertFalse(session.names())

    def test_fetch_error_before_alert(self):
        engine = fake.FakeEngine()
        engine.transport_obj.pin = lambda run, route: False
        engine, session, svc = fake.services(engine=engine)
        report = analyze(Request(ADDRESS, False), svc)
        self.assertIn("No se pudo descargar el repositorio", report.missing[0])
        self.assertFalse(report.found)
        self.assertFalse(session.names())

    def test_budget_exhausted(self):
        engine = fake.FakeEngine()

        def exhaust(run, route):
            run.budgets["read_bytes"] = 0
            return True

        engine.transport_obj.pin = exhaust
        engine, session, svc = fake.services(engine=engine)
        report = analyze(Request(ADDRESS, False), svc)
        self.assertIn("No se pudo descargar el repositorio", report.missing[0])
        self.assertFalse(report.found)


class Unchecked(unittest.TestCase):
    def test_unchecked_is_separate(self):
        domain = Raw("domain", "a.js", 1, "", "ficticio-ejemplo-123.com")
        session = fake.FakeSession(raws=(domain,))
        _, _, svc = fake.services(session=session)
        report = analyze(Request(ADDRESS, False), svc)
        self.assertTrue(any("lista pública" in u for u in report.unchecked))
        self.assertFalse(any("lista pública" in m for m in report.missing))


class VerifiedInstall(unittest.TestCase):
    AUTORUN = Raw("autorun", "package.json", 2, '"postinstall": "node scripts/x.js"', "")

    def run_report(self, install, batch=None, installed=None, raws=None):
        entry = JS.entries[0]
        complete = advisories.Batch((advisories.Reply(entry, (), True),),
                                    (advisories.Publication(entry, date(2020, 1, 1)),),
                                    (Code(entry, (), True),), True)
        session = fake.FakeSession(raws=raws if raws is not None else (self.AUTORUN,), inventory=JS,
                                   adv_batch=complete, observe_batch=batch if batch is not None else clean_install(),
                                   installed=installed)
        _, _, svc = fake.services(session=session)
        return analyze(Request(ADDRESS, install), svc)

    def test_without_install_it_stays_review_with_advice(self):
        report = self.run_report(False)
        self.assertEqual(conclude(report.found, report.missing), "review")
        autorun = next(one for one in report.found if one.code == "autorun")
        self.assertEqual(autorun.level, "aviso")
        self.assertIn("analízalo con instalación", autorun.action)

    def test_clean_install_moves_package_autorun_to_solo(self):
        report = self.run_report(True)
        self.assertTrue(report.installed)
        self.assertEqual(conclude(report.found, report.missing), "nothing")
        solo = [one for one in report.found if one.level == "solo"]
        self.assertEqual([(one.code, one.title) for one in solo], [("autorun_usual", "Al instalar las dependencias")])
        self.assertIn("máquina aislada", solo[0].detail)

    def test_incomplete_install_does_not_move_it(self):
        batch = WatchBatch((), (1, 1), False, ("No se terminó la instalación.",), ())
        report = self.run_report(True, batch=batch)
        self.assertFalse(report.installed)
        self.assertTrue(any(one.code == "autorun" and one.level == "aviso" for one in report.found))
        self.assertNotEqual(conclude(report.found, report.missing), "nothing")

    def test_install_with_an_alert_does_not_move_it(self):
        batch = WatchBatch(trap_events(), (1, 1), True, (), ())
        report = self.run_report(True, batch=batch)
        self.assertEqual(conclude(report.found, report.missing), "no")
        self.assertTrue(any(one.code == "autorun" and one.level == "aviso" for one in report.found))


class Cancel(unittest.TestCase):
    def test_cancel_stops_and_cleans(self):
        _, session, svc = fake.services()
        session.cancelled_flag = True
        engine, session, svc = fake.services(session=session)
        report = analyze(Request(ADDRESS, False), svc)
        self.assertIn("No se pudo descargar el repositorio", report.missing[0])
        self.assertIn("destroy", engine.names())


class Deadlines(unittest.TestCase):
    def test_each_step_sets_its_deadline(self):
        class Recording(fake.FakeSession):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.deadlines = {}

            def read(self, run):
                self.deadlines["read"] = run.deadline
                return super().read(run)

            def collect(self, inventory, run, code=True):
                self.deadlines["collect"] = run.deadline
                return super().collect(inventory, run)

            def observe(self, plan, run):
                self.deadlines["observe"] = run.deadline
                return super().observe(plan, run)

            def installed(self, run):
                self.deadlines["installed"] = run.deadline
                return super().installed(run)

        session = Recording(inventory=JS, observe_batch=clean_install())
        _, _, svc = fake.services(session=session)
        before, after = time.monotonic(), 0.0
        analyze(Request(ADDRESS, True), svc)
        after = time.monotonic()
        for key, seconds in (("read", analysis.READ_SECONDS),
                             ("collect", analysis.PACKAGES_SECONDS),
                             ("observe", analysis.INSTALL_SECONDS),
                             ("installed", analysis.PACKAGES_SECONDS)):
            self.assertGreaterEqual(session.deadlines[key], before + seconds - 5)
            self.assertLessEqual(session.deadlines[key], after + seconds)

    def test_install_runs_after_packages_deadline_expires(self):
        held = []
        real = proxy.serve

        def capture(run, peer, network):
            gateway = real(run, peer, network)
            held.append(gateway)
            return gateway

        entry = JS.entries[0]
        complete = advisories.Batch((advisories.Reply(entry, (), True),),
                                    (advisories.Publication(entry, date(2020, 1, 1)),),
                                    (Code(entry, (), True),), True)

        class Expiring(fake.FakeSession):
            def collect(self, inventory, run, code=True):
                run.deadline = time.monotonic() - 1
                held[0].poll()
                return complete

        session = Expiring(inventory=JS, adv_batch=complete, observe_batch=clean_install())
        _, _, svc = fake.services(session=session)
        with patch("proxy.serve", side_effect=capture):
            report = analyze(Request(ADDRESS, True), svc)
        self.assertIn("observe", session.names())
        self.assertTrue(report.phases.get("install"))
        self.assertFalse(any("No se pudo abrir la salida a internet" in m for m in report.missing))


class OpenFailureText(unittest.TestCase):
    def test_messages_by_step_and_reason(self):
        cases = (
            ("fetch", "cancelled", "No se pudo descargar el repositorio: se canceló el análisis."),
            ("fetch", "deadline", "No se pudo descargar el repositorio: se agotó el tiempo del paso."),
            ("packages", "budget", "No se pudieron revisar los paquetes: se agotó el límite de datos del paso."),
            ("install", "revoked", "No se pudieron instalar las dependencias: el tráfico del sandbox ya se había cerrado."),
            ("delta", "busy", "No se pudo revisar lo que se instaló: el análisis no terminó."),
        )
        for what, reason, expected in cases:
            with self.subTest(what=what, reason=reason):
                self.assertEqual(analysis._open_failure(what, reason), expected)

    def test_install_budget_exhausted_message(self):
        entry = JS.entries[0]
        complete = advisories.Batch((advisories.Reply(entry, (), True),),
                                    (advisories.Publication(entry, date(2020, 1, 1)),),
                                    (Code(entry, (), True),), True)

        class NoBudget(fake.FakeSession):
            def collect(self, inventory, run, code=True):
                run.budgets["install_bytes"] = 0
                return complete

        session = NoBudget(inventory=JS, adv_batch=complete, observe_batch=clean_install())
        _, _, svc = fake.services(session=session)
        report = analyze(Request(ADDRESS, True), svc)
        self.assertFalse(report.installed)
        self.assertNotIn("observe", session.names())
        self.assertIn("No se pudieron instalar las dependencias: se agotó el límite de datos del paso.",
                      report.missing)

    def test_revoked_gateway_message(self):
        held = []
        real = proxy.serve

        def capture(run, peer, network):
            gateway = real(run, peer, network)
            held.append(gateway)
            return gateway

        entry = JS.entries[0]
        complete = advisories.Batch((advisories.Reply(entry, (), True),),
                                    (advisories.Publication(entry, date(2020, 1, 1)),),
                                    (Code(entry, (), True),), True)

        class Revoking(fake.FakeSession):
            def collect(self, inventory, run, code=True):
                held[0].revoke()
                return complete

        session = Revoking(inventory=JS, adv_batch=complete, observe_batch=clean_install())
        _, _, svc = fake.services(session=session)
        with patch("proxy.serve", side_effect=capture):
            report = analyze(Request(ADDRESS, True), svc)
        self.assertFalse(report.installed)
        self.assertIn("No se pudieron instalar las dependencias: el tráfico del sandbox ya se había cerrado.",
                      report.missing)


class CoverageDetailTest(unittest.TestCase):
    def complete(self):
        entry = JS.entries[0]
        return advisories.Batch((advisories.Reply(entry, (), True),),
                                (advisories.Publication(entry, date(2020, 1, 1)),),
                                (Code(entry, (), True),), True)

    def test_counts_and_install_status(self):
        session = fake.FakeSession(inventory=JS, adv_batch=self.complete(), observe_batch=clean_install())
        _, _, svc = fake.services(session=session)
        installed = analyze(Request(ADDRESS, True, True), svc).coverage_detail
        self.assertEqual((installed.dates_checked, installed.dates_total, installed.code_checked,
                          installed.code_total, installed.code_omitted), (1, 1, 1, 1, False))
        self.assertEqual((installed.install_status, installed.install_reason, installed.traffic_incomplete),
                         ("complete", "", False))
        session = fake.FakeSession(inventory=JS, adv_batch=self.complete())
        _, _, svc = fake.services(session=session)
        omitted = analyze(Request(ADDRESS, False, False), svc).coverage_detail
        self.assertEqual((omitted.code_checked, omitted.code_omitted), (0, True))
        self.assertEqual((omitted.install_status, omitted.install_reason), ("omitted", ""))


class PackageCodeOption(unittest.TestCase):
    def complete(self):
        entry = JS.entries[0]
        return advisories.Batch((advisories.Reply(entry, (), True),),
                                (advisories.Publication(entry, date(2020, 1, 1)),),
                                (Code(entry, (), True),), True)

    def run_with(self, request):
        class Session(fake.FakeSession):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.codes = []

            def collect(self, inventory, run, code=True):
                self.codes.append(code)
                return complete

        complete = self.complete()
        session = Session(inventory=JS, adv_batch=complete, observe_batch=clean_install())
        _, _, svc = fake.services(session=session)
        return session, analyze(request, svc)

    def test_default_is_off_and_marks_omitted_once(self):
        session, report = self.run_with(Request(ADDRESS, False))
        self.assertEqual(session.codes, [False])
        omitted = [f for f in report.found if f.code == "package_code_omitted"]
        self.assertEqual(len(omitted), 1)
        self.assertEqual((omitted[0].level, omitted[0].title, omitted[0].detail),
                         ("info", "No se revisó el código de los paquetes",
                          "No se pidió revisarlo; solo se consultaron OSV y las fechas de publicación."))
        self.assertEqual(conclude(report.found, report.missing), "nothing")

    def test_on_passes_true_and_has_no_omitted(self):
        session, report = self.run_with(Request(ADDRESS, False, True))
        self.assertEqual(session.codes, [True])
        self.assertFalse(any(f.code == "package_code_omitted" for f in report.found))

    def test_install_still_authorized_with_code_off(self):
        session, report = self.run_with(Request(ADDRESS, True))
        self.assertTrue(report.installed)
        self.assertIn("observe", session.names())


if __name__ == "__main__":
    unittest.main()
