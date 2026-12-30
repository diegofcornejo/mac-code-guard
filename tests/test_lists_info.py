"""Pruebas de src/lib/lists_info.py: lo que la ventana muestra de las listas, el buscador y los scripts permitidos.

Todo pasa en carpetas temporales, con una raíz de mac-code-guard inventada y el .npmrc de una persona.
"""
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src/lib"), str(ROOT / "src/npm-guard"), str(ROOT / "src/repos")]

import domains  # noqa: E402
import lists_info  # noqa: E402
import lists_store  # noqa: E402
from lists_store import LISTS  # noqa: E402

PROGRAM = ROOT / "src/lib/lists_info.py"
REPO_DATA = ROOT / "src/repos/data"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
UPDATED = "2026-12-29T10:15:00-03:00"
CHECKED = "2026-12-29T11:00:00-03:00"
COM_RDAP = "https://rdap.verisign.com/com/v1/"
FIELDS = ["allowed", "allowedError", "available", "checked", "lists", "updated"]
LIST_FIELDS = ["appliedSha256", "count", "date", "description", "label", "name", "sha256", "source", "updated",
               "version"]


def raw_of(name):
    return (REPO_DATA / name).read_bytes()


def entry_of(name, raw, date=UPDATED, commit=COMMIT):
    """La parte que deja list_update.py apply en etc/lists.json para esa lista."""
    good = lists_store.validate(name, raw)
    return {"date": date, "commit": commit, "sha256": good["sha256"], "count": good["count"], "version": good["version"]}


def pending_of(name, raw, date="2026-12-28"):
    """La parte de esa lista en el manifiesto del repositorio, como la guarda lists-check.json cuando hay una nueva."""
    good = lists_store.validate(name, raw)
    return {"sha256": good["sha256"], "count": good["count"], "date": date, "version": good["version"]}


def grown(name, line=b"nuevo.example\n"):
    """La lista del repositorio con una entrada más."""
    return raw_of(name) + line


class ListsCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.root = self.base / "root"
        self.data = self.base / "data"
        self.data.mkdir()
        self.npmrc = self.base / ".npmrc"
        self.install()

    def install(self, changes=None, manifest=True):
        """Las listas de fábrica y su manifiesto, en la raíz hecha a mano."""
        folder = self.root / "repos/data"
        folder.mkdir(parents=True, exist_ok=True)
        for name in LISTS:
            raw = (changes or {}).get(name, raw_of(name))
            (folder / name).write_bytes(raw)
        if manifest:
            (folder / "lists.json").write_bytes((REPO_DATA / "lists.json").read_bytes())
        return folder

    def apply(self, changes):
        """Las listas que la persona actualizó, en etc/lists."""
        folder = self.root / "etc/lists"
        folder.mkdir(parents=True, exist_ok=True)
        for name, raw in changes.items():
            (folder / name).write_bytes(raw)
        return folder

    def applied(self, entries, updated=UPDATED, version=1):
        (self.root / "etc").mkdir(exist_ok=True)
        document = {"version": version, "updated": updated, "lists": entries}
        (self.root / "etc/lists.json").write_text(json.dumps(document, ensure_ascii=False) + "\n", "utf-8")

    def checked(self, available=None, checked=CHECKED, error=None, commit=COMMIT):
        document = {"checked": checked, "commit": commit, "available": available or {}, "error": error}
        (self.data / "lists-check.json").write_text(json.dumps(document, ensure_ascii=False) + "\n", "utf-8")

    def allowed(self, text):
        self.npmrc.write_text(text, encoding="utf-8")

    def info(self):
        return lists_info.info(root=str(self.root), data=str(self.data), npmrc=str(self.npmrc))

    def search(self, query):
        return lists_info.search(query, root=str(self.root))


class InfoTest(ListsCase):
    def test_info_has_the_five_lists_the_update_date_and_the_allowed_scripts(self):
        known_raw = grown("known.txt")
        self.apply({"known.txt": known_raw})
        self.applied({"known.txt": entry_of("known.txt", known_raw)})
        manifest = json.loads((REPO_DATA / "lists.json").read_text("utf-8"))
        self.checked(available={"pass_through.txt": pending_of("pass_through.txt", grown("pass_through.txt"))})
        self.allowed("allow-scripts=sharp@1.2.3, vite\n")

        got = self.info()
        self.assertEqual(sorted(got), FIELDS)
        self.assertEqual(got["updated"], UPDATED)
        self.assertEqual(got["checked"], CHECKED)
        self.assertEqual(got["available"], ["pass_through.txt"])
        self.assertEqual(got["allowed"], ["sharp@1.2.3", "vite"])
        self.assertIsNone(got["allowedError"])
        self.assertEqual([entry["name"] for entry in got["lists"]], list(LISTS))
        for entry in got["lists"]:
            self.assertEqual(sorted(entry), LIST_FIELDS)
            self.assertTrue(entry["label"] and entry["description"] and entry["source"], entry)
        for entry in got["lists"][1:]:  # las de fábrica, tal como lo dice su manifiesto
            self.assertEqual(entry["count"], manifest["lists"][entry["name"]]["count"])
            self.assertEqual(entry["date"], manifest["lists"][entry["name"]]["date"])
            self.assertEqual(entry["version"], manifest["lists"][entry["name"]]["version"])
            self.assertEqual(entry["updated"], None)
        known = got["lists"][0]
        self.assertEqual(known["updated"], UPDATED)
        self.assertEqual(known["date"], UPDATED[:10])
        self.assertEqual(known["count"], lists_store.validate("known.txt", known_raw)["count"])
        self.assertEqual(known["source"], "Reportes de OSV")
        self.assertEqual(known["sha256"], lists_store.validate("known.txt", known_raw)["sha256"],
                         "la huella de la lista que vale en esta Mac")
        self.assertEqual(known["appliedSha256"], known["sha256"], "lo que dice etc/lists.json que se aplicó")
        suffixes = got["lists"][2]
        self.assertEqual(suffixes["sha256"], lists_store.validate("suffixes.txt", raw_of("suffixes.txt"))["sha256"])
        self.assertIsNone(suffixes["appliedSha256"])
        self.assertEqual(suffixes["source"], "Public Suffix List")
        self.assertRegex(suffixes["version"], r"^\d{4}-\d\d-\d\d_")

    def test_a_damaged_npmrc_does_not_break_the_info(self):
        self.checked()
        self.allowed("allow-scripts=${X}\n")
        got = self.info()
        self.assertEqual(got["allowed"], [])
        self.assertTrue(got["allowedError"])
        self.assertEqual([entry["name"] for entry in got["lists"]], list(LISTS))
        self.assertEqual(got["checked"], CHECKED)

        self.npmrc.unlink()
        self.npmrc.mkdir()
        got = self.info()
        self.assertEqual(got["allowed"], [])
        self.assertTrue(got["allowedError"])
        self.assertEqual(got["checked"], CHECKED)

    def test_a_list_can_be_read_without_the_checked_state_or_the_manifest(self):
        self.checked()
        got = lists_info.info(root=str(self.root), data=str(self.base / "no-existe"), npmrc=str(self.npmrc))
        self.assertIsNone(got["checked"])
        self.assertEqual(got["available"], [])
        self.assertEqual([entry["name"] for entry in got["lists"]], list(LISTS))

    def test_a_list_that_already_has_what_the_search_found_is_not_available(self):
        self.checked(available={
            "known.txt": pending_of("known.txt", grown("known.txt")),
            "rdap.txt": pending_of("rdap.txt", grown("rdap.txt", b"zzz https://rdap.nic.zzz/\n")),
        })
        self.assertEqual(self.info()["available"], ["known.txt", "rdap.txt"])

        # La persona la aplicó: ya no está pendiente.
        self.apply({"known.txt": grown("known.txt")})
        self.applied({"known.txt": entry_of("known.txt", grown("known.txt"))})
        self.assertEqual(self.info()["available"], ["rdap.txt"])

    def test_the_manifest_of_what_was_applied_may_be_damaged_or_incomplete(self):
        self.checked()
        (self.root / "etc").mkdir()
        path = self.root / "etc/lists.json"
        for raw in (b"", b"{", b"[]", b"\xff\xfe", json.dumps({"version": 2, "updated": UPDATED}).encode()):
            with self.subTest(raw=raw):
                path.write_bytes(raw)
                got = self.info()
                self.assertIsNone(got["updated"])
                self.assertEqual([entry["updated"] for entry in got["lists"]], [None] * len(LISTS))

        # Una entrada a la que le faltan datos sirve igual para lo que trae, y no se da por buena una fecha que no sirve.
        grown = raw_of("known.txt") + b"nuevo.example\n"
        self.apply({"known.txt": grown})
        path.write_text(json.dumps({"version": 1, "lists": {
            "known.txt": {"date": "2026-12-29T10:15:00-03:00", "count": 0, "version": 7,
                          "sha256": entry_of("known.txt", grown)["sha256"]},
            "pass_through.txt": {"date": "ayer"},
            "otra.txt": {"sha256": entry_of("known.txt", grown)["sha256"]},
        }}), "utf-8")
        got = self.info()
        self.assertIsNone(got["updated"])
        known = got["lists"][0]
        self.assertEqual(known["updated"], "2026-12-29T10:15:00-03:00")
        self.assertEqual(known["date"], "2026-12-29")
        self.assertEqual(known["count"], lists_store.validate("known.txt", grown)["count"])

    def test_a_list_that_cannot_be_read_is_not_a_list_with_zero_entries(self):
        self.checked()
        (self.root / "repos/data/known.txt").write_bytes(b"esto no es una lista\n")
        (self.root / "repos/data/rdap.txt").unlink()
        got = self.info()
        known, _, _, _, rdap = got["lists"]
        self.assertIsNone(known["count"])
        self.assertIsNone(known["version"])
        self.assertEqual(known["sha256"], hashlib.sha256(b"esto no es una lista\n").hexdigest(),
                         "la huella es de lo que hay, aunque no valide")
        self.assertIsNone(rdap["count"])
        self.assertIsNone(rdap["date"])
        self.assertIsNone(rdap["version"])
        self.assertIsNone(rdap["sha256"])


class SearchTest(ListsCase):
    def setUp(self):
        super().setUp()
        self.install({"known.txt": b"malo.com\nranchito.example\n", "pass_through.txt": b"recibe.com\n"})

    def lists(self, found):
        return {match["list"]: match for match in found["matches"]}

    def test_search_finds_an_exact_domain_in_known(self):
        found = self.search("malo.com")
        self.assertEqual(sorted(found), ["matches", "query"])
        self.assertEqual(found["query"], "malo.com")
        known = self.lists(found)["known.txt"]
        self.assertEqual(known, {"list": "known.txt", "entry": "malo.com", "kind": "exact", "rdap": COM_RDAP})

    def test_search_finds_a_subdomain_covered_by_an_entry(self):
        found = self.lists(self.search("a.b.malo.com"))
        self.assertEqual(found["known.txt"]["entry"], "malo.com")
        self.assertEqual(found["known.txt"]["kind"], "covered")
        found = self.lists(self.search("otro.recibe.com"))
        self.assertEqual(found["pass_through.txt"]["entry"], "recibe.com")
        self.assertEqual(found["pass_through.txt"]["kind"], "covered")
        found = self.lists(self.search("alguien.vercel.app"))["shared_hosting.txt"]
        self.assertEqual([found["entry"], found["kind"]], ["vercel.app", "covered"])

    def test_search_finds_the_rule_of_a_public_suffix(self):
        found = self.lists(self.search("algo.org.uk"))
        self.assertEqual(found["suffixes.txt"]["entry"], "org.uk")
        self.assertEqual(found["suffixes.txt"]["kind"], "covered")
        self.assertEqual(self.lists(self.search("org.uk"))["suffixes.txt"], {
            "list": "suffixes.txt", "entry": "org.uk", "kind": "exact", "rdap": found["suffixes.txt"]["rdap"],
        })
        self.assertEqual(self.lists(self.search("a.ck"))["suffixes.txt"]["entry"], "*.ck")

    def test_an_exception_says_which_suffix_covers_the_domain(self):
        # «!www.ck» dice que www.ck no es una terminación pública: lo que lo cubre es «ck», como en domains._suffix.
        for query, entry in (("www.ck", "ck"), ("foo.www.ck", "ck"), ("city.kawasaki.jp", "kawasaki.jp"),
                             ("city.kobe.jp", "kobe.jp")):
            with self.subTest(query=query):
                found = self.lists(self.search(query))["suffixes.txt"]
                self.assertEqual([found["entry"], found["kind"]], [entry, "covered"])
                self.assertEqual(found["entry"].startswith("!"), False, "una excepción no cubre nada")

    def test_the_suffix_search_agrees_with_domains(self):
        rules = frozenset(raw_of("suffixes.txt").decode("utf-8").split("\n"))
        for query in ("www.ck", "foo.www.ck", "a.ck", "ck", "city.kawasaki.jp", "otra.city.kawasaki.jp",
                      "city.kobe.jp", "algo.org.uk", "org.uk", "ejemplo.com", "com", "a.b.c.d.e.f.g.h.i.j.k.co",
                      "foo.ck", "x.city.yokohama.jp", "ejemplo.zzz"):
            with self.subTest(query=query):
                size = domains._suffix(query, rules)
                found = self.lists(self.search(query)).get("suffixes.txt")
                if not size:
                    self.assertIsNone(found, "domains no lo cubre y tampoco se dice")
                    continue
                self.assertIsNotNone(found, "domains lo cubre con \(size) partes")
                # Una regla comodín como «*.ck» tiene una parte más que la terminación que cubre.
                self.assertEqual(len(found["entry"].split(".")), size)

    def test_search_finds_the_rdap_server_of_the_ending(self):
        found = self.lists(self.search("ejemplo.com"))
        self.assertEqual(found["rdap.txt"], {
            "list": "rdap.txt", "entry": "com " + COM_RDAP, "kind": "server", "rdap": COM_RDAP,
        })
        self.assertEqual(found["suffixes.txt"]["entry"], "com")
        self.assertEqual(found["suffixes.txt"]["rdap"], COM_RDAP)
        self.assertNotIn("known.txt", found)
        self.assertNotIn("pass_through.txt", found)
        self.assertNotIn("shared_hosting.txt", found)

    def test_search_does_not_invent_matches(self):
        for query in ("ejemplo.zzz", "", "   ", "no es un dominio", "malo..com", "-malo.com", "https://"):
            with self.subTest(query=query):
                found = self.search(query)
                self.assertEqual(found["matches"], [])
                self.assertIsInstance(found["query"], str)

    def test_search_ignores_case_spaces_and_paths(self):
        exact = self.lists(self.search("malo.com"))["known.txt"]
        for query in ("  MALO.COM  ", "Malo.Com.", "https://Malo.com/x?y=1#z", "usuario@malo.com:443"):
            with self.subTest(query=query):
                found = self.search(query)
                self.assertEqual(self.lists(found)["known.txt"], exact)
                self.assertEqual(found["query"], "malo.com")

    def test_search_understands_accents_and_punycode(self):
        self.install({"known.txt": b"malo.com\nxn--and-6ma2c.com\n"})
        exact = {"list": "known.txt", "entry": "xn--and-6ma2c.com", "kind": "exact", "rdap": COM_RDAP}
        for query in ("ñandú.com", "  ÑANDÚ.COM ", "n\u0303andu\u0301.com", "xn--and-6ma2c.com", "ñandú.com。"):
            with self.subTest(query=query):
                found = self.search(query)
                self.assertEqual(self.lists(found)["known.txt"], exact)
                self.assertEqual(found["query"], "xn--and-6ma2c.com")

    def test_search_reads_the_lists_that_are_in_use(self):
        self.apply({"known.txt": b"malo.com\nrecien.com\n"})
        self.assertIn("recien.com", [match["entry"] for match in self.search("recien.com")["matches"]])


class CommandLineTest(ListsCase):
    def setUp(self):
        super().setUp()
        self.install({"known.txt": b"malo.com\n"})
        self.applied({"known.txt": entry_of("known.txt", b"malo.com\n")})
        self.allowed("allow-scripts=sharp\n")

    def run_cli(self, *arguments, env=None):
        variables = {"PATH": "/usr/bin:/bin", "HOME": str(self.base), "NPM_CONFIG_USERCONFIG": str(self.npmrc)}
        variables.update(env or {})
        return subprocess.run(["/usr/bin/python3", "-I", "-B", str(PROGRAM), *arguments], capture_output=True, text=True,
                              timeout=120, env=variables)

    def test_info_prints_json(self):
        done = self.run_cli("info", "--root", str(self.root), "--data", str(self.data))
        self.assertEqual(done.returncode, 0, done.stderr)
        got = json.loads(done.stdout)
        self.assertEqual(sorted(got), FIELDS)
        self.assertEqual(got["allowed"], ["sharp"])
        self.assertEqual(got["updated"], UPDATED)
        self.assertEqual([entry["name"] for entry in got["lists"]], list(LISTS))

    def test_search_prints_json(self):
        done = self.run_cli("search", "Malo.com", "--root", str(self.root))
        self.assertEqual(done.returncode, 0, done.stderr)
        found = json.loads(done.stdout)
        self.assertEqual(found["query"], "malo.com")
        self.assertEqual([match["kind"] for match in found["matches"]], ["exact", "covered", "server"])

    def test_usage(self):
        for arguments in ((), ("nada",), ("info", "otra"), ("info", "--root"), ("info", "--nada", "x"),
                          ("search",), ("search", "a", "b"), ("search", "--root", str(self.root))):
            with self.subTest(arguments=arguments):
                done = self.run_cli(*arguments)
                self.assertEqual(done.returncode, 2, done.stderr)
                self.assertEqual(done.stdout, "")
                self.assertIn("Uso: lists_info.py", done.stderr)


if __name__ == "__main__":
    unittest.main()
