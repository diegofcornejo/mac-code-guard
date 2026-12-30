"""Pruebas de src/lib/lists_store.py: qué valida de cada lista, cuál de las dos copias se lee y cómo se escribe el manifiesto."""
import hashlib
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src/lib"), str(ROOT / "src/repos")]

import domains  # noqa: E402
import lists_store  # noqa: E402
from lists_store import Invalid, LISTS, MAX_BYTES  # noqa: E402

DATA = ROOT / "src/repos/data"

VERSION = "2026-12-23_14-22-00_UTC"
VALID = {
    "known.txt": b"# comentarios y nada m\xc3\xa1s\nmalo.com\nsitio-raro.net\n",
    "pass_through.txt": b"# servicios de paso\nwebhook.site\n",
    "suffixes.txt": f"# Terminaciones, versión {VERSION}.\ncom\nco.uk\n*.ck\n!www.ck\n".encode(),
    "shared_hosting.txt": f"# Alojamientos, versión {VERSION}.\nvercel.app\n*.nube.com\n".encode(),
    "rdap.txt": b"# A quien se le pregunta, versi\xc3\xb3n 2026-12-02T20:00:03Z.\ncom https://rdap.nic.example/v1/\n",
}
COUNT = {"known.txt": 2, "pass_through.txt": 1, "suffixes.txt": 4, "shared_hosting.txt": 2, "rdap.txt": 1}


class ValidateTest(unittest.TestCase):
    def test_the_zsh_scripts_have_the_same_list_names(self):
        for path in ("install/install-root.zsh", "install/verify.zsh"):
            with self.subTest(path=path):
                found = re.findall(r"\bLISTS=\(([^)]*)\)", (ROOT / path).read_text("utf-8"))
                self.assertEqual(len(found), 1, path)
                self.assertEqual(found[0].split(), list(LISTS))

    def test_invalid_is_a_value_error(self):
        self.assertTrue(issubclass(Invalid, ValueError))
        self.assertEqual(MAX_BYTES, 5_000_000)
        self.assertEqual(LISTS, ("known.txt", "pass_through.txt", "suffixes.txt", "shared_hosting.txt", "rdap.txt"))

    def test_the_five_real_lists_are_valid_and_count_what_domains_counts(self):
        for name in LISTS:
            raw = (DATA / name).read_bytes()
            with self.subTest(name=name):
                info = lists_store.validate(name, raw)
                self.assertEqual(info["count"], len(domains._listed(name)))
                self.assertEqual(info["sha256"], hashlib.sha256(raw).hexdigest())
                self.assertEqual(set(info), {"sha256", "count", "version"})

    def test_the_public_lists_say_which_version_they_are(self):
        for name in ("suffixes.txt", "shared_hosting.txt", "rdap.txt"):
            text = (DATA / name).read_text("utf-8")
            wanted = re.search(r"versión ([\w:.-]+)\.", text)[1]
            with self.subTest(name=name):
                self.assertEqual(lists_store.validate(name, text.encode("utf-8"))["version"], wanted)
        for name in ("known.txt", "pass_through.txt"):
            with self.subTest(name=name):
                self.assertIsNone(lists_store.validate(name, (DATA / name).read_bytes())["version"])

    def test_comments_and_empty_lines_are_not_entries(self):
        for name, raw in VALID.items():
            with self.subTest(name=name):
                info = lists_store.validate(name, raw)
                self.assertEqual(info["count"], COUNT[name], name)
        self.assertEqual(lists_store.validate("known.txt", b"# uno\n\nmalo.com\n\n# dos\nsitio-raro.net\n\n")["count"], 2)
        self.assertEqual(lists_store.validate("known.txt", b"malo.com")["count"], 1)

    def test_the_version_is_only_read_from_the_header(self):
        raw = b"# Terminaciones, versi\xc3\xb3n 2026-01-01_00-00-00_UTC.\ncom\n# versi\xc3\xb3n 2027-01-01_00-00-00_UTC.\nuk\n"
        self.assertEqual(lists_store.validate("suffixes.txt", raw)["version"], "2026-01-01_00-00-00_UTC")
        for name in ("suffixes.txt", "shared_hosting.txt", "rdap.txt"):
            with self.subTest(name=name):
                without = VALID[name].split(b"\n", 1)[1]
                self.assertRaises(Invalid, lists_store.validate, name, without)

    def test_an_empty_list_is_refused(self):
        for name in LISTS:
            for raw in (b"", b"# solo comentarios\n", b"\n\n"):
                with self.subTest(name=name, raw=raw):
                    self.assertRaises(Invalid, lists_store.validate, name, raw)

    def test_more_than_five_megabytes_is_refused(self):
        many = b"malo.com\n" * (MAX_BYTES // 9 + 1)
        self.assertGreater(len(many), MAX_BYTES)
        self.assertRaises(Invalid, lists_store.validate, "known.txt", many)
        self.assertRaises(Invalid, lists_store.validate, "rdap.txt", b"# versi\xc3\xb3n 1.\n" + b"a" * MAX_BYTES)

    def test_a_line_without_format_is_refused(self):
        for name, lines in {
            "known.txt": [b"no es dominio", b"https://malo.com", b"MALO.com", b"malo", b"malo.com ", b" malo.com",
                          b"*.malo.com", b"!malo.com", b"malo..com", b".malo.com", b"malo.com.", b"malo.com/x"],
            "pass_through.txt": [b"no es dominio", b"https://webhook.site", b"*.webhook.site", b"webhook", b"WEBHOOK.SITE"],
            "suffixes.txt": [b"co uk", b"a.*.uk", b"*.", b"!*", b"com.", b".com", b"COM", b"a." * 12 + b"uk", b"*.co.*",
                             b"a/b", b"a!b", b"a..b"],
            "shared_hosting.txt": [b"co uk", b"a.*.uk", b"vercel.app/x", b"vercel.app "],
        }.items():
            head = b"# versi\xc3\xb3n 1.\n" if name not in ("known.txt", "pass_through.txt") else b"# comentarios\n"
            for line in lines:
                with self.subTest(name=name, line=line):
                    self.assertRaises(Invalid, lists_store.validate, name, head + line + b"\n")
        for line in (b"com http://rdap.nic.example/", b"com https://rdap.nic.example", b"com", b"com ", b"com  https://a/",
                     b"com https://a/ extra", b"COM https://a/", b"com ftp://a/", b"com https://a/x?y",
                     b"https://a/", b"com https://a\x00/"):
            with self.subTest(line=line):
                self.assertRaises(Invalid, lists_store.validate, "rdap.txt", b"# versi\xc3\xb3n 1.\n" + line + b"\n")

    def test_a_repeated_entry_is_refused(self):
        cases = {
            "known.txt": b"# comentarios\nmalo.com\nmalo.com\n",
            "pass_through.txt": b"# comentarios\nwebhook.site\nwebhook.site\n",
            "suffixes.txt": b"# versi\xc3\xb3n 1.\ncom\nco.uk\ncom\n",
            "shared_hosting.txt": b"# versi\xc3\xb3n 1.\nvercel.app\n*.nube.com\nvercel.app\n",
            "rdap.txt": b"# versi\xc3\xb3n 1.\ncom https://rdap.nic.example/v1/\ncom https://rdap.nic.example/v1/\n",
        }
        for name, raw in cases.items():
            with self.subTest(name=name):
                self.assertRaises(Invalid, lists_store.validate, name, raw)
        two = b"# versi\xc3\xb3n 1.\ncom https://uno.example/\ncom https://dos.example/\n"
        self.assertRaises(Invalid, lists_store.validate, "rdap.txt", two)

    def test_an_asterisk_where_it_does_not_go_is_refused(self):
        for line in (b"*.malo.com", b"*", b"malo.*.com", b"*malo.com"):
            with self.subTest(line=line):
                self.assertRaises(Invalid, lists_store.validate, "known.txt", b"# comentarios\n" + line + b"\n")
        for line in (b"*", b"*.", b"*.com", b"*.co.uk"):
            with self.subTest(line=line):
                self.assertRaises(Invalid, lists_store.validate, "pass_through.txt", b"# comentarios\n" + line + b"\n")
        self.assertEqual(lists_store.validate("suffixes.txt", b"# versi\xc3\xb3n 1.\n*.ck\n!www.ck\n")["count"], 2)
        self.assertEqual(lists_store.validate("shared_hosting.txt", b"# versi\xc3\xb3n 1.\n*.nube.com\n")["count"], 1)

    def test_a_name_outside_the_five_lists_or_not_utf8_is_refused(self):
        for name in ("otra.txt", "../known.txt", "", "/etc/passwd", "known.txt.bak"):
            with self.subTest(name=name):
                self.assertRaises(Invalid, lists_store.validate, name, VALID["known.txt"])
        self.assertRaises(Invalid, lists_store.validate, "known.txt", b"malo.com\n\xff\n")


class ResolveTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.data, self.overlay = self.base / "data", self.base / "lists"
        self.data.mkdir()
        self.overlay.mkdir()
        (self.data / "known.txt").write_bytes(b"de-fabrica.com\n")
        (self.overlay / "known.txt").write_bytes(b"actualizado.com\n")
        (self.data / "suffixes.txt").write_bytes(b"# versi\xc3\xb3n 1.\ncom\n")
        (self.data / "pass_through.txt").write_bytes(b"webhook.site\n")

    def test_the_updated_copy_wins_when_it_is_there(self):
        path = lists_store.resolve("known.txt", str(self.data), str(self.overlay))
        self.assertEqual(path, str(self.overlay / "known.txt"))
        self.assertEqual(lists_store.read("known.txt", str(self.data), str(self.overlay)), b"actualizado.com\n")

    def test_the_factory_copy_is_read_when_the_updated_one_is_missing(self):
        path = lists_store.resolve("suffixes.txt", str(self.data), str(self.overlay))
        self.assertEqual(path, str(self.data / "suffixes.txt"))
        self.assertEqual(lists_store.read("suffixes.txt", str(self.data), str(self.overlay)), b"# versi\xc3\xb3n 1.\ncom\n")

    def test_without_an_overlay_the_factory_copy_is_read(self):
        for overlay in (None, "", str(self.base / "no-existe")):
            with self.subTest(overlay=overlay):
                self.assertEqual(lists_store.resolve("pass_through.txt", str(self.data), overlay),
                                 str(self.data / "pass_through.txt"))
                self.assertEqual(lists_store.read("pass_through.txt", str(self.data), overlay), b"webhook.site\n")

    def test_a_link_or_a_folder_in_the_overlay_is_not_a_list(self):
        (self.overlay / "pass_through.txt").symlink_to(self.data / "pass_through.txt")
        (self.overlay / "suffixes.txt").mkdir()
        self.assertEqual(lists_store.resolve("pass_through.txt", str(self.data), str(self.overlay)),
                         str(self.data / "pass_through.txt"))
        self.assertEqual(lists_store.resolve("suffixes.txt", str(self.data), str(self.overlay)),
                         str(self.data / "suffixes.txt"))
        self.assertEqual(lists_store.read("pass_through.txt", str(self.data), str(self.overlay)), b"webhook.site\n")

    def test_a_link_or_a_folder_in_the_data_folder_is_refused(self):
        (self.data / "rdap.txt").symlink_to(self.data / "known.txt")
        (self.data / "shared_hosting.txt").mkdir()
        for name in ("rdap.txt", "shared_hosting.txt"):
            with self.subTest(name=name):
                self.assertRaises(Invalid, lists_store.read, name, str(self.data), str(self.overlay))

    def test_a_list_that_is_not_one_of_the_five_is_refused(self):
        for name in ("otra.txt", "../known.txt", str(self.data / "known.txt"), ""):
            with self.subTest(name=name):
                self.assertRaises(Invalid, lists_store.resolve, name, str(self.data), str(self.overlay))
                self.assertRaises(Invalid, lists_store.read, name, str(self.data), str(self.overlay))

    def test_a_missing_list_says_so(self):
        self.assertRaises(FileNotFoundError, lists_store.read, "shared_hosting.txt", str(self.data), str(self.overlay))
        self.assertRaises(FileNotFoundError, lists_store.read, "pass_through.txt", str(self.base / "nada"),
                          str(self.overlay))

    def test_a_list_over_five_megabytes_is_refused_when_reading(self):
        (self.overlay / "rdap.txt").write_bytes(b"a" * (MAX_BYTES + 1))
        self.assertRaises(Invalid, lists_store.read, "rdap.txt", str(self.data), str(self.overlay))


class ManifestTest(unittest.TestCase):
    def dates(self, **changes):
        dates = dict.fromkeys(LISTS, "2026-12-29")
        dates.update(changes)
        return dates

    def test_the_manifest_has_the_five_lists_in_order(self):
        result = lists_store.manifest(str(DATA), self.dates())
        self.assertEqual(list(result), ["version", "lists"])
        self.assertEqual(result["version"], 1)
        self.assertEqual(list(result["lists"]), list(LISTS))
        for name in LISTS:
            info = lists_store.validate(name, (DATA / name).read_bytes())
            entry = result["lists"][name]
            with self.subTest(name=name):
                self.assertEqual(list(entry), ["sha256", "count", "date", "version"])
                self.assertEqual(entry, {"sha256": info["sha256"], "count": info["count"], "date": "2026-12-29",
                                         "version": info["version"]})
        for name in ("known.txt", "pass_through.txt"):
            self.assertIsNone(result["lists"][name]["version"])
        for name in ("suffixes.txt", "shared_hosting.txt", "rdap.txt"):
            self.assertIsInstance(result["lists"][name]["version"], str)

    def test_each_list_keeps_its_own_date(self):
        dates = {"known.txt": "2026-12-29", "pass_through.txt": "2026-12-28", "suffixes.txt": "2026-12-27",
                 "shared_hosting.txt": "2026-12-26", "rdap.txt": "2026-12-25"}
        result = lists_store.manifest(str(DATA), dates)
        self.assertEqual({name: entry["date"] for name, entry in result["lists"].items()}, dates)

    def test_a_date_that_is_missing_or_does_not_exist_is_refused(self):
        for dates in ({name: "2026-12-29" for name in LISTS[1:]}, self.dates(**{"rdap.txt": ""}),
                      self.dates(**{"known.txt": "ayer"}), self.dates(**{"known.txt": "2026-13-01"}),
                      self.dates(**{"known.txt": "2026-12-29T00:00:00Z"}), self.dates(**{"known.txt": 20261229}),
                      self.dates(**{"known.txt": "2026-2-3"})):
            with self.subTest(dates=dates):
                self.assertRaises(Invalid, lists_store.manifest, str(DATA), dates)

    def test_a_broken_list_cannot_be_in_the_manifest(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        data = Path(folder.name)
        for name in LISTS:
            (data / name).write_bytes(VALID[name])
        self.assertIsNone(next(iter(lists_store.manifest(str(data), self.dates())["lists"].values()))["version"])
        (data / "rdap.txt").write_bytes(b"# versi\xc3\xb3n 1.\ncom http://sin-cifrar.example/\n")
        self.assertRaises(Invalid, lists_store.manifest, str(data), self.dates())


class ManifestErrorsTest(unittest.TestCase):
    def good(self):
        return lists_store.manifest(str(DATA), dict.fromkeys(LISTS, "2026-12-29"))

    def test_a_good_manifest_has_nothing_to_say(self):
        self.assertIsNone(lists_store.manifest_errors(self.good()))

    def test_what_is_not_a_manifest_is_refused(self):
        for bad in ([], "texto", 7, None, {}, {"version": 2, "lists": self.good()["lists"]},
                    {"version": "1", "lists": self.good()["lists"]}, {"version": 1}, {"version": 1, "lists": []},
                    {"version": 1, "lists": {}}):
            with self.subTest(bad=bad):
                self.assertIsInstance(lists_store.manifest_errors(bad), str)

    def test_a_manifest_without_one_of_the_five_lists_is_refused(self):
        for name in LISTS:
            manifest = self.good()
            del manifest["lists"][name]
            with self.subTest(name=name):
                problem = lists_store.manifest_errors(manifest)
                self.assertIsInstance(problem, str)
                self.assertIn(name, problem)
        extra = self.good()
        extra["lists"]["otra.txt"] = dict(extra["lists"]["known.txt"])
        self.assertIsInstance(lists_store.manifest_errors(extra), str)

    def test_a_broken_entry_is_refused(self):
        changes = {
            "known.txt": [("sha256", "abc"), ("sha256", "A" * 64), ("sha256", 7), ("count", 0), ("count", -1),
                          ("count", "1"), ("count", True), ("count", 1.5), ("date", "ayer"), ("date", "2026-02-30"),
                          ("date", 20261229), ("version", "1"), ("version", 1)],
            "suffixes.txt": [("version", None), ("version", ""), ("version", "x" * 41), ("version", 7)],
            "rdap.txt": [("sha256", None), ("date", "")],
        }
        for name, broken in changes.items():
            for key, value in broken:
                manifest = self.good()
                manifest["lists"][name][key] = value
                with self.subTest(name=name, key=key, value=value):
                    problem = lists_store.manifest_errors(manifest)
                    self.assertIsInstance(problem, str)
                    self.assertIn(name, problem)
        for entry in ({}, {"sha256": "0" * 64}, {**self.good()["lists"]["known.txt"], "extra": 1},
                      "texto", None, []):
            manifest = self.good()
            manifest["lists"]["known.txt"] = entry
            with self.subTest(entry=entry):
                self.assertIsInstance(lists_store.manifest_errors(manifest), str)


if __name__ == "__main__":
    unittest.main()
