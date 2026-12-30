"""Pruebas de src/repos/domain_checks.py y de lo que baja src/lib/download.py. Sin red: `get` es simulado, o habla con un
servidor en 127.0.0.1. La lista pública también es inventada: la de verdad es GPL-3 y no se copia aquí."""
import collections
import gc
import gzip
import http.server
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import tracemalloc
import unittest
import urllib.error
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src/repos"), str(ROOT / "src/lib")]

import domain_checks  # noqa: E402
from domain_checks import LIST, Note, Seen, ask_server, check, own_names  # noqa: E402
from domains import known_names, rdap_server, registrable  # noqa: E402
from download import NotFound, TooBig, download, next_of  # noqa: E402
from store import Store  # noqa: E402

TODAY = date(2026, 12, 25)
HEAD = b"# Title: una lista inventada\n# License: ninguna\n#\n"
NO_LIST = "La lista pública de dominios peligrosos no se pudo leer: ningún dominio se comparó con ella."


def listing(*names):
    return HEAD + "".join(f"{name}\n" for name in names).encode()


def registered(text):
    """Lo que contesta un registro de un dominio que se registró ese día."""
    return json.dumps({"objectClassName": "domain", "events": [
        {"eventAction": "expiration", "eventDate": "2030-01-01T00:00:00Z"}, {"eventAction": "registration", "eventDate": text},
        {"eventAction": "last changed", "eventDate": "2026-12-20T00:00:00Z"}]}).encode()


def ago(days):
    return registered(f"{TODAY - timedelta(days)}T10:20:30.5Z")


def seen(name, where="src/a.js", line=1, counts=True, in_package=False):
    return Seen(name, where, line, counts, in_package)


class CheckCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name) / "datos"
        self.store = Store(str(self.data))
        self.answers = {LIST: listing("otro-sitio.com", "mas-sitios.net")}  # y un dominio, lo que dice su registro
        self.asked = []

    def get(self, url, seconds, limit):
        self.asked.append(url)
        answer = self.answers.get(url if url == LIST else url.rpartition("/")[2], ago(4000))
        if callable(answer):
            answer = answer()
        if isinstance(answer, Exception):
            raise answer
        return answer

    def check(self, *names, today=TODAY, **options):
        """Las notas y lo que quedó sin comprobar de esos nombres, o de esos `Seen`."""
        found = [seen(one) if isinstance(one, str) else one for one in names]
        return check(found, today, options.pop("get", self.get), options.pop("folder", self.store), **options)

    def let_finish(self, before):
        """Espera a los hilos que `check` dejó trabajando: todavía pueden preguntar algo."""
        for thread in set(threading.enumerate()) - set(before):
            thread.join(10)
            self.assertFalse(thread.is_alive())

    def codes(self, *names, **options):
        notes, unchecked = self.check(*names, **options)
        self.assertEqual(unchecked, [])
        return [(note.code, note.name) for note in notes]


class DateTest(CheckCase):
    def test_how_old_is_recent(self):
        """En el proyecto, 180 días. En un paquete, un año. Entre los dos, el proyecto lo cuenta aparte."""
        project = {0: "domain_new", 179: "domain_new", 180: "domain_young", 364: "domain_young", 365: None, 9000: None}
        package = {0: "domain_new", 179: "domain_new", 180: "domain_new", 364: "domain_new", 365: None, 9000: None}
        self.answers.update({f"sitio-{days}.com": ago(days) for days in project})
        for in_package, wanted in ((False, project), (True, package)):
            with self.subTest(in_package=in_package):
                found = [seen(f"a.sitio-{days}.com", "x", days, in_package=in_package) for days in wanted]
                notes, unchecked = self.check(*found)
                self.assertEqual(notes, [
                    Note(code, f"a.sitio-{days}.com", "x", days, days) for days, code in wanted.items() if code])
                self.assertEqual(unchecked, [])

    def test_one_question_answers_for_every_place(self):
        self.answers["sitio-raro.com"] = ago(200)
        notes, _ = self.check(seen("a.sitio-raro.com", "lib/x.js", 3, in_package=True), seen("b.sitio-raro.com", "src/y.js", 4),
                              seen("a.sitio-raro.com", "src/z.js", 5, counts=False))
        self.assertEqual(notes, [Note("domain_new", "a.sitio-raro.com", "lib/x.js", 3, 200),
                                 Note("domain_young", "b.sitio-raro.com", "src/y.js", 4, 200)])
        self.assertEqual(len(self.asked), 2)

    def test_nobody_has_it_registered(self):
        self.answers["sitio-libre.com"] = NotFound()
        note = Note("domain_unregistered", "a.sitio-libre.com", "src/a.js", 1, None)
        self.assertEqual(self.check("a.sitio-libre.com"), ([note], []))

    def test_written_in_other_ways(self):
        for text in ("2026-12-15T23:59:59Z", "2026-12-15T00:00:00.123456Z", "2026-12-15T00:00:00+03:00", "2026-12-15"):
            self.answers["sitio-raro.com"] = registered(text)
            self.assertEqual([note.days for note in self.check("sitio-raro.com")[0]], [10], text)
        again = json.loads(registered("2001-01-01T00:00:00Z"))
        again["events"].append({"eventAction": "registration", "eventDate": "2026-12-15T00:00:00Z"})
        self.answers["sitio-raro.com"] = json.dumps(again).encode()  # con dos, la última
        self.assertEqual([note.days for note in self.check("sitio-raro.com")[0]], [10])

    def test_registered_today_where_it_is_already_tomorrow(self):
        """Los registros dan la hora de Londres. En América, de noche, un dominio recién registrado tiene la fecha de mañana."""
        self.answers["sitio-raro.com"] = ago(-1)
        self.assertEqual(self.check("sitio-raro.com"), ([Note("domain_new", "sitio-raro.com", "src/a.js", 1, 0)], []))

    def test_without_a_date_it_is_never_clean(self):
        whole = json.loads(ago(3))
        odd = {
            "futura": ago(-2), "sin fecha": json.dumps({"events": whole["events"][:1]}), "sin nada": b"", "vacía": b"{}",
            "cortada": ago(3)[:-9], "página": b"<!DOCTYPE html><html></html>", "más de 64 KB": ago(3) + b" " * 100_000,
            "otra forma": json.dumps([whole]), "otra lista": b'{"events": {"eventAction": "registration"}}',
            "otros datos": b'{"events": [3, null]}', "número": b'{"events": [{"eventAction": "registration", "eventDate": 3}]}',
            "lista": b'{"events": [{"eventAction": "registration", "eventDate": ["2026-12-20"]}]}',
            "no es una fecha": registered("ayer"), "no es un día": registered("2026-13-45T00:00:00Z"), "bytes": b"\xff\xfe\xff",
            "muy honda": b'{"events":' + b"[" * 60_000, "número enorme": b'{"events":' + b"9" * 60_000,
            "lenta": TimeoutError(), "sin red": urllib.error.URLError("x"), "muy grande": TooBig(),
            "se niega": urllib.error.HTTPError("x", 429, "x", {}, None),
        }
        for name, answer in odd.items():
            with self.subTest(name):
                self.answers["sitio-raro.com"] = answer.encode() if isinstance(answer, str) else answer
                self.assertEqual(self.check("a.sitio-raro.com", "sitio-bueno.com"),
                                 ([], ["No se pudo saber cuándo se registró sitio-raro[.]com."]))

    def test_endings_that_do_not_say_the_date(self):
        self.assertIsNone(rdap_server("sitio-raro.io"))
        self.assertEqual(self.check("a.sitio-raro.io", "sitio-raro.sh"),
                         ([], ["No se pudo saber cuándo se registraron sitio-raro[.]io y sitio-raro[.]sh."]))
        self.assertEqual(self.asked, [LIST])

    def test_long_list_of_names_is_cut(self):
        said = self.check(*(f"sitio-{number:02}.io" for number in range(13)))[1]
        names = ", ".join(f"sitio-{number:02}[.]io" for number in range(10))
        self.assertEqual(said, [f"No se pudo saber cuándo se registraron {names} y 3 más."])

    def test_shared_hosting_is_not_asked(self):
        """Su fecha es la del alojamiento, y no dice nada de quien lo usa."""
        self.assertEqual(self.codes("algo.vercel.app", "a.b.github.io", "vercel.app"), [])
        self.assertEqual(self.asked, [LIST])


class AskedTest(CheckCase):
    def test_only_the_main_domain_goes_out(self):
        sent = []
        self.check(seen("clave-secreta.api.sitio-raro.com", "src/privado.js"), seen("x.y.otro-raro.co.uk"),
                   seen("no-cuenta.com", counts=False), get=lambda *order: sent.append(order) or self.get(*order))
        self.assertEqual(sorted(url for url, _, _ in sent), [
            LIST, "https://rdap.nominet.uk/uk/domain/otro-raro.co.uk",
            "https://rdap.verisign.com/com/v1/domain/sitio-raro.com"])
        self.assertTrue(LIST.startswith("https://raw.githubusercontent.com/hagezi/"))
        limits = {url: (round(seconds), limit) for url, seconds, limit in sent}
        self.assertEqual(limits.pop(LIST), (60, 40_000_000))
        self.assertEqual(set(limits.values()), {(5, 65536)})

    def test_no_question_waits_more_than_what_is_left(self):
        sent = []
        with mock.patch.object(domain_checks, "LIST_NEEDS", 0):
            self.check("sitio-raro.com", get=lambda *order: sent.append(order) or self.get(*order), seconds=3)
        self.assertEqual([round(seconds) for _, seconds, _ in sent], [3, 3])

    def test_two_hundred_questions_and_the_project_goes_first(self):
        notes, unchecked = self.check(*(seen(f"paquete-{number}.com", in_package=True) for number in range(150)),
                                      *(seen(f"proyecto-{number}.com") for number in range(150)))
        asked = [url.rpartition("/")[2] for url in self.asked if url != LIST]
        self.assertEqual(len(asked), 200)
        self.assertEqual(collections.Counter(name.partition("-")[0] for name in asked), {"proyecto": 150, "paquete": 50})
        self.assertEqual({name.partition("-")[0] for name in asked[:140]}, {"proyecto"})
        self.assertEqual(notes, [])
        self.assertEqual(unchecked, ["No se pudo saber cuándo se registraron "
                                     + ", ".join(f"paquete-{number}[.]com" for number in range(50, 60)) + " y 90 más."])

    def test_two_at_a_time_for_each_server_and_the_list_meanwhile(self):
        lock, now, most = threading.Lock(), collections.Counter(), collections.Counter()
        # La lista, y dos de cada servidor: si una esperara a otra, no pasaría nadie
        together = threading.Barrier(5, timeout=10)
        first = collections.Counter()

        def get(url, seconds, limit):
            server = url.split("/")[2]
            with lock:
                now[server] += 1
                most[server] = max(most[server], now[server])
                first[server] += 1
                is_first = first[server] <= 2
            if is_first:
                together.wait()
            time.sleep(0.01)
            with lock:
                now[server] -= 1
            return self.get(url, seconds, limit)

        # «.com» y «.net» son del mismo servidor
        names = [f"sitio-{number}.{ending}" for number in range(6) for ending in ("com", "net", "org")]
        self.assertEqual(self.check(*names, get=get), ([], []))
        self.assertEqual(sorted(most.values()), [1, 2, 2])
        self.assertEqual(len(self.asked), 19)

    def test_all_the_servers_together_have_a_limit_and_the_list_goes_first(self):
        """Hay 379 servidores, y la Terminal deja tener abiertos 256 archivos. Si no alcanza, que no falte la lista."""
        lines = (ROOT / "src/repos/data/rdap.txt").read_text().splitlines()
        endings = {line.split()[1]: line.split()[0] for line in lines if not line.startswith("#")}
        names = [f"sitio-raro.{ending}" for ending in endings.values() if registrable(f"sitio-raro.{ending}")]
        self.assertGreater(len(names), 200)
        limit, lock, now, most = domain_checks.MAX_OPEN, threading.Lock(), [0], [0]
        together = threading.Barrier(limit, timeout=10)  # si fueran menos a la vez, no pasaría nadie
        started = []

        def get(*order):
            with lock:
                started.append(order[0])
                is_first, now[0] = len(started) <= limit, now[0] + 1
                most[0] = max(most[0], now[0])
            if is_first:
                together.wait()
            time.sleep(0.005)
            with lock:
                now[0] -= 1
            return self.get(*order)

        self.assertEqual(self.check(*names[:150], get=get), ([], []))
        self.assertEqual((most[0], len(self.asked)), (limit, 151))
        self.assertIn(LIST, started[:limit])
        self.assertLess(limit * 2, 128)  # cada una es un archivo, o dos si la anterior no soltó el suyo

    def test_with_little_room_the_order_is_the_list_and_then_the_project(self):
        found = [seen("paquete.com", in_package=True), seen("paquete.org", in_package=True), seen("a.com"), seen("b.com"),
                 seen("a.org")]
        with mock.patch.object(domain_checks, "MAX_OPEN", 1):
            self.assertEqual(self.check(*found), ([], []))
        self.assertEqual([url.rpartition("/")[2] for url in self.asked],
                         [LIST.rpartition("/")[2], "a.com", "b.com", "a.org", "paquete.com", "paquete.org"])

    def test_all_together_have_a_limit(self):
        """También si `get` no termina nunca. Lo que sí contestó se dice."""
        free, before = threading.Event(), threading.enumerate()
        self.addCleanup(free.set)
        names = [f"lento-{number}.com" for number in range(3)]
        self.answers.update({name: lambda: free.wait(30) for name in (*names, LIST)}, **{"nuevo.org": ago(3)})
        start = time.monotonic()
        with mock.patch.object(domain_checks, "LIST_NEEDS", 1):
            notes, unchecked = self.check(*names, "nuevo.org", seconds=1)
        self.assertLess(time.monotonic() - start, 5)
        self.assertEqual([(note.code, note.name) for note in notes], [("domain_new", "nuevo.org")])
        self.assertEqual(unchecked, [
            NO_LIST, "No se pudo saber cuándo se registraron lento-0[.]com, lento-1[.]com y lento-2[.]com."])
        free.set()  # lo que quedó esperando termina, y no pregunta nada más
        self.let_finish(before)
        self.assertEqual(len(self.asked), 4)

    def test_nothing_to_ask(self):
        self.assertEqual(self.check(), ([], []))
        self.assertEqual(self.check(seen("sitio-raro.com", counts=False)), ([], []))
        self.assertEqual(self.asked, [])


class KnownTest(CheckCase):
    def test_known_everywhere_and_never_asked(self):
        """También en un comentario, y aunque la lista pública lo tenga."""
        ours, theirs = sorted(own_names())[0], sorted(known_names())[0]
        self.answers[LIST] = listing(ours, theirs)
        found = [seen(f"a.{ours}", "README.md", 7, counts=False), seen(theirs, "demo", 0, in_package=True), seen(ours)]
        self.assertEqual(self.check(*found), ([Note("domain_known", one.name, one.where, one.line, None) for one in found], []))
        self.assertEqual(self.asked, [])

    def test_a_domain_added_to_known_in_the_overlay_is_known(self):
        import domains
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        overlay = Path(folder.name)
        (overlay / "known.txt").write_text("solo-actualizado.example\n", "utf-8")
        self.addCleanup(setattr, domains, "OVERLAY", domains.OVERLAY)
        domains.OVERLAY = str(overlay)
        self.assertEqual(self.codes("a.solo-actualizado.example"), [("domain_known", "a.solo-actualizado.example")])
        self.assertEqual(self.asked, [])

    def test_pass_through_services(self):
        """Se dicen siempre. La fecha y la lista, como con cualquiera."""
        self.assertEqual(self.codes(seen("x.webhook.site", counts=False)), [("domain_pass_through", "x.webhook.site")])
        self.assertEqual(self.asked, [])
        self.answers.update({LIST: listing("webhook.site"), "webhook.site": ago(3)})
        codes = [code for code, _ in self.codes("x.webhook.site")]
        self.assertEqual(codes, ["domain_pass_through", "domain_listed", "domain_new"])

    def test_indicators_are_the_ones_that_zsh_reads(self):
        file = ROOT / "src/lib/indicators.zsh"
        said = subprocess.run(["/bin/zsh", "-fc", 'source "$1"; print -r -- $C2_DOMAINS', "-", str(file)],
                              env={}, stdout=subprocess.PIPE, check=True).stdout.decode()
        self.assertEqual(own_names(), frozenset(said.split()))
        self.assertGreater(len(own_names()), 1)
        self.assertEqual(self.codes(*sorted(own_names())), [("domain_known", name) for name in sorted(own_names())])

    def test_without_the_indicators_it_fails(self):
        """Seguir sin ellos sería decir que no hay nada."""
        with tempfile.TemporaryDirectory() as folder:
            for text in (None, "", "export C2_DOMAINS=''\n", "export C2_DOMAINS=' '\n", "# export C2_DOMAINS='a.com'\n"):
                file = Path(folder) / "indicators.zsh"
                if text is not None:
                    file.write_text(text)
                with self.subTest(text), mock.patch.object(domain_checks, "INDICATORS", str(file)):
                    self.assertRaises((OSError, ValueError), self.check, "sitio-raro.com")


class ListTest(CheckCase):
    def later(self, days):
        """Que pasen esos días. La lista de hoy es otra, y el último intento ya no cuenta."""
        self.asked.clear()
        self.store.remove("public-list-tried")
        return TODAY + timedelta(days)

    def test_a_name_covers_what_is_below(self):
        others = [f"malo-{number}.com" for number in range(200)]
        self.answers[LIST] = listing("sitio-raro.com", "a.sitio-hondo.com", "raro.net", "uk", "com", *others)
        self.assertEqual(self.codes("a.b.sitio-raro.com", "sitio-raro.com", "x.a.sitio-hondo.com"),
                         [("domain_listed", name) for name in ("a.b.sitio-raro.com", "sitio-raro.com", "x.a.sitio-hondo.com")])
        self.assertEqual(self.codes("sitio-hondo.com", "b.sitio-hondo.com", "otro-raro.net", "sitio-raro.com.ar", "sitio.co.uk",
                                    "xsitio-raro.com", seen("sitio-raro.com", counts=False)), [])

    def test_name_with_many_parts(self):
        """Se compara por sus últimas 16 partes: la lista no tiene nombres más largos."""
        deep = "x." * 14 + "sitio-hondo.com"
        self.answers[LIST] = listing("sitio-raro.com", deep)
        listed = ["a." * 100 + "sitio-raro.com", deep, "a." + deep, "a." * 90 + deep]
        self.assertEqual(self.codes(*listed, "a." * 100 + "sitio-hondo.com", deep[2:]),
                         [("domain_listed", name) for name in listed])

    def test_list_with_longer_names_is_cut(self):
        """Se guardan sus últimas 16 partes, y así también salen sus vecinos, que son del mismo dueño. Si por uno se rechazara
        la lista, bastaría con meterlo para dejar a todos sin ella."""
        names = [f"malo-{number}.com" for number in range(100)]
        of_17, of_40 = "x." * 15 + "sitio-hondo.com", "y." * 38 + "sitio-largo.com"
        self.answers[LIST] = listing(*names[:50], of_17, of_40, *names[50:])
        listed = [of_17, "a." + of_17, "z" + of_17[1:], of_40, "a.b.c." + of_40, "malo-0.com", "a." * 50 + "malo-99.com"]
        self.assertEqual(self.codes(*listed, "x." * 10 + "sitio-hondo.com", "sitio-largo.com", "malo-100.com"),
                         [("domain_listed", name) for name in listed])

    def test_longer_name_that_is_badly_written_is_odd(self):
        names = [f"malo-{number}.com" for number in range(100)]
        for bad in ("x." * 15 + "SITIO.com", "x." * 15 + ".sitio.com", "x." * 15 + "un sitio.com", "x" * 250 + ".com"):
            with self.subTest(bad[-20:]):
                self.later(0)
                self.store.remove("public-list.txt")
                self.answers[LIST] = listing(*names, bad)
                self.assertEqual(self.codes("malo-3.com"), [("domain_listed", "malo-3.com")])
                self.later(0)
                self.store.remove("public-list.txt")
                self.answers[LIST] = listing(*names, bad, bad)  # dos de cada cien ya son muchas
                self.assertEqual(self.check("malo-3.com"), ([], [NO_LIST]))

    def test_very_long_line_is_one_odd_line(self):
        """No se copia entera, y su final no es un nombre de la lista, tampoco si cae justo donde se corta."""
        names = [f"malo-{number}.com" for number in range(100)]
        longest = ".".join(["a" * 63] * 3 + ["b" * 57, "com"])
        self.assertEqual(len(longest), 253)
        self.check("sitio-raro.com")  # ya leyó sus propias listas
        for size in (*range(240, 260), 254 * 3, 2_000_000):
            with self.subTest(size=size):
                self.later(0)
                self.store.remove("public-list.txt")
                self.answers[LIST] = listing(*names, longest, "b" * size + ".x.cola.com") + b"# " + b"c" * size + b".cola.com\n"
                tracemalloc.start()
                try:
                    self.assertEqual(self.codes(longest, "malo-99.com", "cola.com", "x.cola.com"),
                                     [("domain_listed", longest), ("domain_listed", "malo-99.com")])
                    self.assertLess(tracemalloc.get_traced_memory()[1], 1_000_000)
                finally:
                    tracemalloc.stop()

    def test_shared_hosting_is_compared(self):
        self.answers[LIST] = listing("malo.vercel.app")
        self.assertEqual(self.codes("malo.vercel.app", "bueno.vercel.app"), [("domain_listed", "malo.vercel.app")])

    def test_once_a_day(self):
        self.answers[LIST] = listing("sitio-raro.com")
        for _ in range(3):
            self.assertEqual(self.codes("sitio-raro.com"), [("domain_listed", "sitio-raro.com")])
        self.assertEqual(self.asked.count(LIST), 1)
        self.answers[LIST] = listing("sitio-nuevo.com")
        self.assertEqual(self.codes("sitio-nuevo.com", today=self.later(1)), [("domain_listed", "sitio-nuevo.com")])
        self.assertEqual(self.asked.count(LIST), 1)

    def test_the_day_may_go_back(self):
        """Al viajar hacia el oeste, la de hoy tiene la fecha de mañana."""
        self.codes("sitio-raro.com")
        self.assertEqual(self.codes("otro-sitio.com", today=self.later(-1)), [("domain_listed", "otro-sitio.com")])
        self.assertNotIn(LIST, self.asked)
        self.codes("otro-sitio.com", today=self.later(-2))
        self.assertIn(LIST, self.asked)

    def test_saved_one_is_used_for_seven_days(self):
        self.codes("sitio-raro.com")
        self.answers[LIST] = OSError("sin red")
        for days in (1, 7):
            self.assertEqual(self.codes("otro-sitio.com", today=self.later(days)), [("domain_listed", "otro-sitio.com")])
            self.assertIn(LIST, self.asked)
        self.assertEqual(self.check("otro-sitio.com", today=self.later(8)), ([], [NO_LIST]))
        self.answers[LIST] = listing("otro-sitio.com")
        self.assertEqual(self.codes("otro-sitio.com", today=self.later(8)), [("domain_listed", "otro-sitio.com")])

    def test_failed_attempt_is_not_repeated_within_an_hour(self):
        for answer in (OSError("sin red"), TimeoutError(), NotFound(), TooBig(), b"", b"<html>", HEAD):
            with self.subTest(answer=answer):
                self.answers[LIST] = answer
                self.later(0)
                self.assertEqual(self.check("otro-sitio.com"), ([], [NO_LIST]))
                self.assertEqual(self.check("otro-sitio.com"), ([], [NO_LIST]))
                self.assertEqual(self.asked.count(LIST), 1)
        self.answers[LIST] = listing("otro-sitio.com")
        for ago_, is_asked in ((3500, False), (-3500, True), (3700, True)):  # si el reloj retrocedió, no se queda esperando
            self.later(0)
            self.store.remove("public-list.txt")
            self.store.write("public-list-tried", str(int(time.time()) - ago_))
            self.assertEqual(self.check("otro-sitio.com")[1], [] if is_asked else [NO_LIST])
            self.assertEqual(LIST in self.asked, is_asked, ago_)

    def test_mark_that_says_nothing_is_not_an_attempt(self):
        """Si no, nadie la volvería a escribir y esa persona se quedaría sin lista para siempre."""
        for mark in (b"", b"ayer", b"-5", b"1e9", "\u00b2".encode(), b"9" * 100, b"9" * 101, b"\xff" * 5000, b"\n" * 200_000):
            with self.subTest(mark[:9], size=len(mark)):
                self.later(0)
                self.store.remove("public-list.txt")
                self.store.write("public-list-tried", mark)
                self.assertEqual(self.codes("otro-sitio.com"), [("domain_listed", "otro-sitio.com")])
                self.assertAlmostEqual(int(self.store.read("public-list-tried")), time.time(), delta=60)

    def test_without_time_it_is_not_an_attempt(self):
        """Quien ya gastó sus segundos en otra cosa no deja una hora sin lista a los demás."""
        for seconds in (0, 1, 4.9):
            self.assertEqual(self.check("otro-sitio.com", seconds=seconds)[1][0], NO_LIST)
            self.assertNotIn(LIST, self.asked)
        self.assertEqual(self.codes("otro-sitio.com", seconds=5), [("domain_listed", "otro-sitio.com")])
        self.asked.clear()
        self.assertEqual(self.codes("otro-sitio.com", seconds=1), [("domain_listed", "otro-sitio.com")])  # la guardada sirve

    def test_cut_attempt_counts_as_failed(self):
        """Con Ctrl-C mientras baja, la próxima instalación tampoco espera."""
        def stop(*_):
            raise KeyboardInterrupt

        before = threading.enumerate()
        with mock.patch.object(domain_checks, "next_of", stop):
            self.assertRaises(KeyboardInterrupt, self.check, "otro-sitio.com")
        self.let_finish(before)
        self.asked.clear()
        self.assertEqual(self.check("otro-sitio.com"), ([], [NO_LIST]))
        self.assertNotIn(LIST, self.asked)

    def test_odd_list_does_not_replace_the_saved_one(self):
        names = [f"malo-{number}.com" for number in range(100)]
        good = self.answers[LIST] = listing(*names)
        self.assertEqual(self.codes("malo-3.com"), [("domain_listed", "malo-3.com")])
        page = b"<!DOCTYPE html>\n<html lang=\"en\">\n" + b"<p>Not a list of names, see github.com.</p>\n" * 200 + b"</html>\n"
        odd = {
            "vacía": b"", "sin nombres": HEAD, "cortada": good.replace(HEAD, good)[:-5], "cortada al principio": good[:9],
            "página": page, "página con nombres": good + page, "dos raras de cada cien": good + b"hola\n" * 2,
            "menos de la mitad": listing(*names[:49]), "con mayúsculas": good.upper(),
            "en una línea": good.replace(b"\n", b" ") + b"\n", "palabras": b"hola\n" * 200,
            "de Windows": good.replace(b"\n", b"\r\n"), "con otras letras": good.decode().encode("utf-16"),
        }
        for name, answer in odd.items():
            with self.subTest(name):
                self.answers[LIST] = answer
                self.assertEqual(self.codes("malo-3.com", "malo-99.com", today=self.later(1)),
                                 [("domain_listed", "malo-3.com"), ("domain_listed", "malo-99.com")])
                self.assertIn(LIST, self.asked)
        self.answers[LIST] = listing("nuevo.com", *names)
        with mock.patch.object(domain_checks, "MAX_LIST", len(self.answers[LIST]) - 1):
            self.assertEqual(self.codes("nuevo.com", "malo-3.com", today=self.later(1)), [("domain_listed", "malo-3.com")])
        self.answers[LIST] = listing("nuevo.com", *names[:49])  # la mitad ya sirve
        self.assertEqual(self.codes("malo-99.com", "nuevo.com", today=self.later(1)), [("domain_listed", "nuevo.com")])

    def test_short_list_is_taken_when_the_saved_one_is_too_old(self):
        """Si de verdad se achicó, no se puede quedar para siempre sin lista."""
        self.answers[LIST] = listing(*(f"malo-{number}.com" for number in range(100)))
        self.codes("sitio-raro.com")
        self.answers[LIST] = listing("malo-3.com")
        self.assertEqual(self.codes("malo-99.com", today=self.later(7)), [("domain_listed", "malo-99.com")])
        self.assertEqual(self.codes("malo-3.com", "malo-99.com", today=self.later(8)), [("domain_listed", "malo-3.com")])

    def test_few_odd_lines_do_not_spoil_the_list(self):
        self.answers[LIST] = listing(*(f"malo-{number}.com" for number in range(200)), "", "MALO.com", "# fin")
        self.assertEqual(self.codes("malo-3.com"), [("domain_listed", "malo-3.com")])

    def test_saved_one_that_is_damaged_is_not_clean(self):
        """A esa carpeta puede escribir cualquier programa, y un corte de luz puede dejar un archivo a medias."""
        file = self.data / "public-list.txt"
        self.codes("sitio-raro.com")
        whole = file.read_bytes()
        for content in (whole[:-3], whole[:-20], whole[:12], b"", b"x\n" + whole, b"\n", b"\xff" * 99, b"# ayer 3\n" + whole,
                        b"# 2026-12-25\n" + whole, b"# 2026-12-25 -1\n" + whole, b"# 2026-13-45 3\n" + whole):
            with self.subTest(content=content[:20]):
                file.write_bytes(content)
                self.answers[LIST] = OSError("sin red")
                self.later(0)
                self.assertEqual(self.check("otro-sitio.com"), ([], [NO_LIST]))
                self.answers[LIST] = listing("otro-sitio.com")
                self.later(0)
                self.assertEqual(self.codes("otro-sitio.com"), [("domain_listed", "otro-sitio.com")])

    def test_without_the_folder_nothing_is_downloaded(self):
        """Sin poder guardarla, se bajaría entera en cada instalación."""
        self.assertEqual(self.check("otro-sitio.com", folder=None), ([], [NO_LIST]))
        victim = self.data.parent / "otro"
        victim.write_text("original")
        (self.data / "public-list-tried").symlink_to(victim)
        self.assertEqual(self.check("otro-sitio.com"), ([], [NO_LIST]))
        self.assertNotIn(LIST, self.asked)
        (self.data / "public-list-tried").unlink()
        (self.data / "public-list.txt").symlink_to(victim)
        self.assertEqual(self.check("otro-sitio.com"), ([], [NO_LIST]))
        self.assertEqual(victim.read_text(), "original")

    def test_saved_one_is_never_whole_in_memory(self):
        self.answers[LIST] = listing(*(f"malo-{number:06}.com" for number in range(100_000)))
        size = len(self.answers[LIST])
        self.codes("sitio-raro.com")
        self.check("malo-099999.com")  # ya leyó sus propias listas
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        self.assertEqual(self.codes("malo-099999.com"), [("domain_listed", "malo-099999.com")])
        self.assertLess(tracemalloc.get_traced_memory()[1], size / 4)


    def test_memory_does_not_depend_on_how_a_name_is_written(self):
        """Los nombres los escribe un atacante, y todo esto corre en la Mac antes de instalar."""
        self.codes("sitio-raro.com")
        long_end = ".".join(["a" * 4] * 12 + ["y" * 63, "x" * 63])
        shapes = {"muchas partes": "a." * 121 + "n{:05}.com", "16 partes largas": long_end + ".n{:05}" + "z" * 55 + ".com"}
        for shape, text in shapes.items():
            found = [seen(text.format(number)) for number in range(1000)]
            self.assertTrue(250 <= len(found[0].name) <= 253 and registrable(found[0].name), found[0].name)
            with self.subTest(shape):
                tracemalloc.start()
                try:
                    self.assertEqual(self.check(*found)[0], [])
                    self.assertLess(tracemalloc.get_traced_memory()[1] / len(found), 2000)
                finally:
                    tracemalloc.stop()


class WaitTest(unittest.TestCase):
    """`next_of`, con la que esperan esta revisión y npm-guard."""

    def test_wait_that_ends_at_once_does_not_last_forever(self):
        """En Python 3.9, `SimpleQueue.get` con un tiempo que se acaba apenas empieza puede no terminar nunca, si la cola está
        vacía y nadie lo había visto todavía. Pasa una vez en cientos de miles: esta cola falla siempre que podría pasar."""
        class Fragile:
            def __init__(self, *items):
                self.items, self.is_seen_empty, self.waits = list(items), False, []

            def get_nowait(self):
                self.is_seen_empty = not self.items
                return self.get(0)

            def get(self, timeout):
                if self.items:
                    return self.items.pop(0)
                if not self.is_seen_empty:
                    raise AssertionError("podría no terminar nunca")
                self.waits.append(timeout)
                time.sleep(timeout)
                raise queue.Empty()

        for seconds in (-1, 0, 0.001, 0.6):
            with self.subTest(seconds):
                answers = Fragile("a", "b")
                self.assertEqual([next_of(answers, seconds), next_of(answers, seconds)], ["a", "b"])
                start = time.monotonic()
                self.assertRaises(TimeoutError, next_of, answers, seconds)
                self.assertGreaterEqual(time.monotonic() - start, seconds)
                self.assertLessEqual(max(answers.waits), max(0, min(0.5, seconds)))


class ServerTest(unittest.TestCase):
    """`ask_server`, que es el `get` de verdad, con dos servidores propios."""

    @classmethod
    def setUpClass(cls):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                cls.asked.append((self.server.server_port, self.path, self.headers))
                code, headers, body = cls.answers[self.path]
                self.send_response(code)
                for name, value in {"Content-Length": str(len(body)), **headers}.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        cls.answers, cls.asked = {}, []
        servers = [http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) for _ in range(2)]
        for server in servers:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            cls.addClassCleanup(server.server_close)
            cls.addClassCleanup(server.shutdown)
        cls.ours, cls.other = (f"http://127.0.0.1:{server.server_port}" for server in servers)

    def setUp(self):
        self.answers.clear()
        self.asked.clear()
        patch = mock.patch.dict(os.environ, {"no_proxy": "*"})
        patch.start()
        self.addCleanup(patch.stop)

    def test_answers_and_errors(self):
        self.answers.update({"/a": (200, {}, ago(3)), "/no": (404, {}, b"{}"), "/mal": (500, {}, b"{}"),
                             "/z": (200, {"Content-Encoding": "gzip"}, gzip.compress(b"x" * 5000)),
                             "/corta": (200, {"Content-Length": "99"}, b"{")})
        self.assertEqual(ask_server(f"{self.ours}/a", 5, 5000), ago(3))
        self.assertIs(type(ask_server(f"{self.ours}/z", 5, 5000)), bytes)
        for path, limit, error in (("/z", 4999, TooBig), ("/no", 5000, NotFound), ("/mal", 5000, OSError),
                                   ("/corta", 5000, EOFError)):
            with self.subTest(path):
                self.assertRaises(error, ask_server, self.ours + path, 5, limit)
        self.assertIn("application/rdap+json", self.asked[0][2]["Accept"])

    def test_redirect_to_another_server_is_refused(self):
        self.answers.update({"/aqui": (302, {"Location": "/b"}, b""), "/b": (200, {}, b"hola"),
                             "/dos": (301, {"Location": "/fuera"}, b"")})
        self.assertEqual(ask_server(f"{self.ours}/aqui", 5, 5000), b"hola")
        for code in (301, 302, 303, 307):
            for place in (self.other, self.other.replace("http:", ""), self.ours.replace("127.0.0.1", "localhost"),
                          self.ours.replace("http:", "https:")):
                self.answers["/fuera"] = (code, {"Location": f"{place}/b"}, b"")
                for path in ("/fuera", "/dos"):
                    with self.subTest(code=code, place=place, path=path), self.assertRaises(urllib.error.HTTPError):
                        ask_server(self.ours + path, 5, 5000)
        self.assertEqual([port for port, _, _ in self.asked if str(port) in self.other], [])

    def test_npm_guard_still_follows_them(self):
        self.answers.update({"/fuera": (302, {"Location": f"{self.other}/b"}, b""), "/b": (200, {}, b"hola")})
        self.assertEqual(download(f"{self.ours}/fuera", None, 5, 5000), b"hola")

    def test_connections_of_what_failed_are_closed(self):
        """Un error de urllib tiene adentro su conexión. Guardados todos hasta el final, 200 dominios que no existen dejaban
        abiertos 200 archivos de los 256 que puede tener un programa de la Terminal."""
        most, count = [0], 60

        def get(*order):
            most[0] = max(most[0], len(os.listdir("/dev/fd")))
            return ask_server(*order)

        gc.disable()  # que las cierre el programa, y no Python cuando le toque limpiar
        self.addCleanup(gc.enable)
        for code, headers, said in ((404, {}, 0), (500, {}, 1), (302, {"Location": f"{self.other}/b"}, 1)):
            self.answers.update({f"/domain/sitio-{number}.com": (code, headers, b"{}") for number in range(count)})
            before = most[0] = len(os.listdir("/dev/fd"))
            with self.subTest(code), mock.patch.object(domain_checks, "rdap_server", lambda _: f"{self.ours}/"):
                notes, unchecked = check([seen(f"sitio-{number}.com") for number in range(count)], TODAY, get, None, 20)
                self.assertEqual((len(notes), len(unchecked)), (0 if said else count, 1 + said))  # la lista, y la fecha
                self.assertLess(most[0] - before, count / 4)

    def test_whole_check_with_a_real_server(self):
        self.answers.update({"/lista": (200, {}, listing("sitio-raro.com")), "/domain/sitio-raro.com": (200, {}, ago(3)),
                             "/domain/sitio-libre.com": (404, {}, b"")})
        found = [seen("a.sitio-raro.com"), seen("sitio-libre.com")]
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(domain_checks, "LIST", f"{self.ours}/lista"), \
                mock.patch.object(domain_checks, "rdap_server", lambda _: f"{self.ours}/"):
            notes, unchecked = check(found, TODAY, ask_server, Store(folder + "/datos"), 20)
        self.assertEqual([(note.code, note.name, note.days) for note in notes], [
            ("domain_listed", "a.sitio-raro.com", None), ("domain_new", "a.sitio-raro.com", 3),
            ("domain_unregistered", "sitio-libre.com", None)])
        self.assertEqual(unchecked, [])


if __name__ == "__main__":
    unittest.main()
