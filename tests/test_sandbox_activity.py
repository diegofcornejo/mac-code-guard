"""Observador y atribución simulados: eventos en memoria, sin red, sin gestores ni paquetes reales."""
import sys
import time
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/repos"))

import activity
import protocol
from activity import Traffic, interpret, motive
from guest.install import InstallPlan, Root, roots
from guest.packages import Entry, Inventory
from guest.watch import Batch, Event, ObserverLost, observe

TRAP = "~/.ssh/id_ed25519"
EVIL = "ficticio-evil-123.com"


def spawn(proc, parent=0, program="", pid=0):
    return Event("spawn", proc=proc, pid=pid, parent=parent, program=program)


def access(proc, path, mode):
    return Event("access", proc=proc, path=path, mode=mode)


def connect(proc, name):
    return Event("connect", proc=proc, name=name)


def exit_(proc):
    return Event("exit", proc=proc)


def scenario(events):
    """Asigna la secuencia 1..N y cierra con «end», como lo haría un observador sano."""
    numbered = [event._replace(seq=number) for number, event in enumerate(events, 1)]
    return numbered + [Event("end", seq=len(events))]


class FakeTools:
    verified = True

    def __init__(self, events=()):
        self.events = tuple(events)
        self.calls = []

    def pinned(self, program, version, run):
        self.calls.append(("pin", program, version))
        return self.verified

    def install(self, root, manager, run):
        self.calls.append(("install", root.folder, manager))
        yield from self.events


def make_run():
    return protocol.Run("simulado", time.monotonic() + 30, {}, lambda: False)


PLAN = InstallPlan((Root("", "npm"),), True, ())


def run(events, traffic=(), plan=None):
    batch = observe(plan or PLAN, make_run(), FakeTools(events))
    return interpret(batch, traffic)


class Attribution(unittest.TestCase):
    def test_same_process_or_child(self):
        same = scenario([spawn(1, program="npm"), access(1, TRAP, "read"), connect(1, EVIL), exit_(1)])
        self.assertEqual([c.name for c in run(same, [Traffic(EVIL, "open")]).candidates], [EVIL])
        child = scenario([spawn(1, program="npm"), access(1, TRAP, "read"),
                          spawn(2, parent=1, program="node"), connect(2, EVIL), exit_(2), exit_(1)])
        self.assertEqual([c.name for c in run(child, [Traffic(EVIL, "open")]).candidates], [EVIL])

    def test_reverse_siblings_recycled_dubious(self):
        # orden inverso: conecta antes de leer
        reverse = scenario([spawn(1, program="npm"), connect(1, EVIL), access(1, TRAP, "read"), exit_(1)])
        self.assertFalse(run(reverse, [Traffic(EVIL, "open")]).candidates)
        # hermanos: ninguno creó al otro
        siblings = scenario([spawn(1, program="npm"), spawn(2, program="sh"),
                             access(1, TRAP, "read"), connect(2, EVIL), exit_(1), exit_(2)])
        self.assertFalse(run(siblings, [Traffic(EVIL, "open")]).candidates)
        # pid reciclado: proc 1 lee y sale; proc 2, con el mismo pid, conecta
        recycled = scenario([spawn(1, pid=5, program="npm"), access(1, TRAP, "read"), exit_(1),
                             spawn(2, pid=5, program="node"), connect(2, EVIL), exit_(2)])
        self.assertFalse(run(recycled, [Traffic(EVIL, "open")]).candidates)
        # relación dudosa: el conector no se vio nacer, o su creador no se conoce
        unseen = scenario([spawn(1, program="npm"), access(1, TRAP, "read"), connect(99, EVIL), exit_(1)])
        self.assertFalse(run(unseen, [Traffic(EVIL, "open")]).candidates)
        orphan = scenario([spawn(1, program="npm"), access(1, TRAP, "read"),
                           spawn(2, parent=42, program="node"), connect(2, EVIL), exit_(2), exit_(1)])
        self.assertFalse(run(orphan, [Traffic(EVIL, "open")]).candidates)

    def test_observer_lost(self):
        gap = [spawn(1, program="npm")._replace(seq=1), access(1, TRAP, "read")._replace(seq=3),
               Event("end", seq=2)]
        batch = observe(PLAN, make_run(), FakeTools(gap))
        self.assertFalse(batch.complete)
        self.assertTrue(batch.missing)
        cut = [spawn(1, program="npm")._replace(seq=1), exit_(1)._replace(seq=2)]  # sin «end»
        self.assertTrue(observe(PLAN, make_run(), FakeTools(cut)).missing)

        class Lost(FakeTools):
            def install(self, root, manager, run):
                raise ObserverLost()

        batch = observe(PLAN, make_run(), Lost())
        self.assertFalse(batch.complete)
        self.assertIn("observador", " ".join(batch.missing))
        # interpretar lo incompleto exige revisión, y no lo dice limpio
        result = interpret(Batch((), (0, 1), False, batch.missing), ())
        self.assertTrue(result.missing)
        self.assertTrue(any(one.code == "install_incomplete" for one in result.found))

    def test_trap_list_is_not_read(self):
        listing = scenario([spawn(1, program="node"), access(1, "~/.ssh/", "list"), exit_(1)])
        self.assertFalse(any(one.code == "trap_read" for one in run(listing).found))
        reading = scenario([spawn(1, program="node"), access(1, TRAP, "read"), exit_(1)])
        self.assertTrue(any(one.code == "trap_read" for one in run(reading).found))

    def test_ssh_for_git_is_not_a_trap(self):
        git = scenario([spawn(1, program="git"), spawn(2, parent=1, program="ssh"),
                        access(2, TRAP, "read"), exit_(2), exit_(1)])
        self.assertFalse(any(one.code == "trap_read" for one in run(git).found))
        other = scenario([spawn(1, program="node"), access(1, TRAP, "read"), exit_(1)])
        self.assertTrue(any(one.code == "trap_read" for one in run(other).found))

    def test_ssh_exempt_only_when_launched_by_git(self):
        # ssh hijo de git (para bajar una dependencia): no es leer la trampa
        by_git = scenario([spawn(1, program="git"), spawn(2, parent=1, program="ssh"),
                           access(2, TRAP, "read"), exit_(2), exit_(1)])
        self.assertFalse(any(one.code == "trap_read" for one in run(by_git).found))
        # ssh hijo de otra cosa (un instalador): sí es leer la trampa
        by_installer = scenario([spawn(1, program="node"), spawn(2, parent=1, program="ssh"),
                                 access(2, TRAP, "read"), exit_(2), exit_(1)])
        self.assertTrue(any(one.code == "trap_read" for one in run(by_installer).found))


class Signals(unittest.TestCase):
    def test_private_attempt(self):
        events = scenario([spawn(1, program="npm"), connect(1, "192.168.1.1"), exit_(1)])
        result = run(events, [Traffic("192.168.1.1", "nonpublic")])
        self.assertTrue(any(one.code == "private_attempt" for one in result.found))

    def test_persistence(self):
        alive = scenario([spawn(1, program="npm"), spawn(2, parent=1, program="node"), exit_(1)])
        self.assertTrue(any(one.code == "persistence" for one in run(alive).found))
        autostart = scenario([spawn(1, program="npm"), access(1, "~/.bashrc", "write"), exit_(1)])
        self.assertTrue(any(one.code == "persistence" for one in run(autostart).found))

    def test_unknown_destination_with_and_without_date(self):
        events = scenario([spawn(1, program="npm"), connect(1, EVIL), exit_(1)])
        plain = run(events, [Traffic(EVIL, "open")])
        self.assertTrue(any(one.code == "unknown_destination" for one in plain.found))
        self.assertNotIn("2026-05-01", plain.found[0].detail)
        dated = run(events, [Traffic(EVIL, "open", date(2026, 5, 1))])
        unknown = next(one for one in dated.found if one.code == "unknown_destination")
        self.assertIn("2026-05-01", unknown.detail)
        registry = scenario([spawn(1, program="npm"), connect(1, "registry.npmjs.org"), exit_(1)])
        found = run(registry, [Traffic("registry.npmjs.org", "open")]).found
        self.assertFalse(any(one.code == "unknown_destination" for one in found))

    def test_never_block_known_destinations(self):
        for name in ("registry.npmjs.org", "github.com", "93.184.216.34", "vercel.app"):
            with self.subTest(name=name):
                events = scenario([spawn(1, program="npm"), access(1, TRAP, "read"),
                                   connect(1, name), exit_(1)])
                self.assertFalse(run(events, [Traffic(name, "open")]).candidates)

    def test_never_block_passthrough(self):
        with patch.object(activity, "kind_of", return_value="pass_through"):
            events = scenario([spawn(1, program="npm"), access(1, TRAP, "read"),
                               connect(1, "ficticio-paso-123.com"), exit_(1)])
            self.assertFalse(run(events, [Traffic("ficticio-paso-123.com", "open")]).candidates)

    def test_shared_hosting_blocks_only_the_tenant(self):
        tenant = "ficticio-inquilino.vercel.app"
        events = scenario([spawn(1, program="npm"), access(1, TRAP, "read"), connect(1, tenant), exit_(1)])
        self.assertEqual([c.name for c in run(events, [Traffic(tenant, "open")]).candidates], [tenant])

    def test_loss_of_attribution_has_no_candidate(self):
        # el observador no vio quién conectó: el tráfico queda sin botón
        events = scenario([spawn(1, program="npm"), access(1, TRAP, "read"), exit_(1)])
        result = run(events, [Traffic(EVIL, "open")])
        self.assertTrue(any(one.code == "unknown_destination" for one in result.found))
        self.assertFalse(result.candidates)


class Motive(unittest.TestCase):
    def test_candidate_motive_carries_the_whole_reason(self):
        events = scenario([spawn(1, program="npm"), access(1, TRAP, "read"),
                           Event("connect", proc=1, name=EVIL, package="ficticio-pkg 1.0.0"), exit_(1)])
        batch = observe(PLAN, make_run(), FakeTools(events))
        result = interpret(batch, [Traffic(EVIL, "open")], repository="ficticio/repo", today=date(2026, 5, 1))
        self.assertEqual(len(result.candidates), 1)
        for piece in ("2026-05-01", "~/.ssh/id_ed25519", "ficticio/repo", "ficticio-pkg 1.0.0"):
            self.assertIn(piece, result.candidates[0].reason)

    def test_clean_and_repeatable(self):
        reason = motive(created=date(2026, 5, 1), trap=TRAP, repository="ficticio/repo",
                        package="ficticio-pkg 1.0.0")
        for piece in ("2026-05-01", "~/.ssh/id_ed25519", "ficticio/repo", "ficticio-pkg 1.0.0"):
            self.assertIn(piece, reason)
        hostile = motive(created=date(2026, 5, 1), trap="x", repository="a\n\x1b[31mrojo", package="p")
        self.assertNotIn("\n", hostile)
        self.assertNotIn("\x1b", hostile)
        self.assertEqual(motive(created=date(2026, 5, 1)), motive(created=date(2026, 5, 1)))


class Plan(unittest.TestCase):
    def test_roots(self):
        inv = Inventory((Entry("npm", "a", "1.0.0", True, "registry", "package.json", ()),), ())
        plan = roots(inv)
        self.assertTrue(plan.applies)
        self.assertEqual([r.folder for r in plan.roots], [""])
        entries = tuple(Entry("npm", f"a{n}", "1.0.0", True, "registry", f"sub{n}/package.json", ())
                        for n in range(5))
        plan = roots(Inventory(entries, ()))
        self.assertEqual([r.folder for r in plan.roots], ["sub0", "sub1", "sub2"])
        self.assertEqual(plan.left_out, ("sub3", "sub4"))
        no_js = Inventory((Entry("PyPI", "a", "1.0.0", True, "registry", "requirements.txt", ()),), ())
        self.assertFalse(roots(no_js).applies)
        lock = Inventory((Entry("npm", "a", "1.0.0", True, "registry", "pnpm-lock.yaml", ()),), ())
        self.assertEqual(roots(lock).roots[0].manager, "pnpm")

    def test_not_applicable_observes_nothing(self):
        batch = observe(InstallPlan((), False, ()), make_run(), FakeTools())
        self.assertTrue(batch.complete)
        self.assertEqual(batch.coverage, (0, 0))
        self.assertFalse(batch.missing)

    def test_observe_complete(self):
        batch = observe(PLAN, make_run(), FakeTools(scenario([spawn(1, program="npm"), exit_(1)])))
        self.assertTrue(batch.complete)
        self.assertEqual(batch.coverage, (1, 1))
        self.assertEqual(len(batch.events), 2)
        tools = FakeTools()
        tools.verified = False
        self.assertTrue(observe(PLAN, make_run(), tools).missing)

    def test_left_out_folders_are_not_reviewed(self):
        # raíz con package.json y subcarpetas: se instala solo la raíz y las demás quedan sin revisar
        plan = InstallPlan((Root("", "npm"),), True, ("sub1", "sub2"))
        batch = observe(plan, make_run(), FakeTools(scenario([spawn(1, program="npm"), exit_(1)])))
        self.assertTrue(batch.complete)
        self.assertEqual(batch.coverage, (1, 1))
        result = interpret(batch, ())
        finding = next((one for one in result.found if one.code == "left_out"), None)
        self.assertIsNotNone(finding)
        self.assertEqual(finding.level, "no_revisado")
        self.assertIn("sub1", finding.what)
        self.assertIn("sub2", finding.what)


if __name__ == "__main__":
    unittest.main()
