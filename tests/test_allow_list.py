"""Pruebas de src/npm-guard/allow_list.py: leer y cambiar allow-scripts en el .npmrc de la persona.

Se conservan los bytes ajenos, los comentarios, el BOM y los finales de línea, y lo que no tiene forma válida no se escribe.
"""
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src/lib"), str(ROOT / "src/npm-guard")]

import allow_list  # noqa: E402


class AllowListCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.npmrc = self.home / ".npmrc"


class PathTest(AllowListCase):
    def test_the_environment_wins_over_the_home(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NPM_CONFIG_USERCONFIG", None)
            os.environ.pop("npm_config_userconfig", None)
            self.assertEqual(allow_list.path(str(self.home)), str(self.npmrc))
        with mock.patch.dict(os.environ, {"npm_config_userconfig": str(self.npmrc)}):
            self.assertEqual(allow_list.path("/otra"), str(self.npmrc))
        with mock.patch.dict(os.environ, {"NPM_CONFIG_USERCONFIG": str(self.npmrc),
                                          "npm_config_userconfig": "/otra/.npmrc"}):
            self.assertEqual(allow_list.path("/otra"), str(self.npmrc))

    def test_without_environment_it_is_in_the_home(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NPM_CONFIG_USERCONFIG", None)
            os.environ.pop("npm_config_userconfig", None)
            self.assertEqual(allow_list.path(), os.path.join(os.path.expanduser("~"), ".npmrc"))


class ReadTest(AllowListCase):
    def test_a_missing_file_has_nothing_allowed(self):
        self.assertEqual(allow_list.read(str(self.npmrc)), [])

    def test_it_reads_like_npm(self):
        for text, wanted in (
            ("allow-scripts=b,a@1.2.3, @x/y@^2 ,,\n", ["b", "a@1.2.3", "@x/y@^2"]),
            ("allow-scripts=\n", []), ("", []),
            ("allow-scripts=a ; nota\r\n", ["a"]),
            ("\ufeffallow-scripts='a,b'\n", ["a", "b"]),
            ("allow-scripts=a\nallow-scripts[]=b\nallow-scripts=c\n", ["a", "b", "c"]),
            ("[x] ; y\nallow-scripts=a\n", ["a"]),
            ("allow-scripts=p,sharp@1.0.0 || 1.0.1\n", ["p", "sharp@1.0.0 || 1.0.1"]),
            ("allow-scripts=a\n[x]\nallow-scripts=b\n", ["a"]),
            (";allow-scripts=a\nno-allow-scripts=b\n", []),
            ("# allow-scripts=a\n", []),
        ):
            with self.subTest(text=text):
                self.npmrc.write_text(text, encoding="utf-8")
                self.assertEqual(allow_list.read(str(self.npmrc)), wanted)

    def test_what_cannot_be_read_or_understood_is_a_value_error(self):
        for text in ("allow-scripts=${X}", 'allow-scripts="a', "allow-scripts", '"allow-scripts"=a',
                     "allow-scripts=a'b", "allow-scripts=a\\,b"):
            with self.subTest(text=text):
                self.npmrc.write_text(text, encoding="utf-8")
                with self.assertRaises(ValueError):
                    allow_list.read(str(self.npmrc))
        self.npmrc.unlink()
        self.npmrc.mkdir()
        with self.assertRaises(ValueError):
            allow_list.read(str(self.npmrc))

    def test_a_very_big_file_is_not_read(self):
        self.npmrc.write_text("#" * (1024 * 1024) + "\nallow-scripts=a\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            allow_list.read(str(self.npmrc))

    def test_a_link_is_read_where_it_points(self):
        real = self.home / "real.npmrc"
        real.write_text("allow-scripts=a\n", encoding="utf-8")
        self.npmrc.symlink_to(real)
        self.assertEqual(allow_list.read(str(self.npmrc)), ["a"])


class ChangeTest(AllowListCase):
    def test_add_creates_the_file_if_it_is_missing(self):
        result = allow_list.change(["sharp", "esbuild@0.21.5", "@x/y@1.0.0"], [], str(self.npmrc))
        self.assertEqual(result, ["sharp", "esbuild@0.21.5", "@x/y@1.0.0"])
        self.assertEqual(self.npmrc.read_text("utf-8"), "allow-scripts=sharp,esbuild@0.21.5,@x/y@1.0.0\n")
        self.assertEqual(allow_list.read(str(self.npmrc)), result)
        self.assertEqual(stat.S_IMODE(self.npmrc.stat().st_mode), 0o600)

    def test_add_keeps_comments_bom_crlf_and_other_lines(self):
        self.npmrc.write_bytes(
            b"\xef\xbb\xbf# paquetes permitidos\r\n"
            b"registry=https://es.example # mio\r\n"
            b"allow-scripts=sharp ; vieja\r\n"
            b"save-exact=true\r\n")
        result = allow_list.change(["esbuild", "sharp", "@s/x@1.2.3"], [], str(self.npmrc))
        self.assertEqual(result, ["sharp", "esbuild", "@s/x@1.2.3"])
        self.assertEqual(self.npmrc.read_bytes(),
                         b"\xef\xbb\xbf# paquetes permitidos\r\n"
                         b"registry=https://es.example # mio\r\n"
                         b"allow-scripts=sharp,esbuild,@s/x@1.2.3\r\n"
                         b"save-exact=true\r\n")
        self.assertEqual(allow_list.read(str(self.npmrc)), result)

    def test_add_does_not_repeat_and_keeps_what_was_there(self):
        self.npmrc.write_text("allow-scripts=p,sharp@1.0.0 || 1.0.1,a b\n", encoding="utf-8")
        result = allow_list.change(["sharp", "sharp", "c"], [], str(self.npmrc))
        self.assertEqual(result, ["p", "sharp@1.0.0 || 1.0.1", "a b", "sharp", "c"])
        self.assertEqual(self.npmrc.read_text("utf-8"), "allow-scripts=p,sharp@1.0.0 || 1.0.1,a b,sharp,c\n")
        result = allow_list.change([], ["sharp"], str(self.npmrc))
        self.assertEqual(result, ["p", "a b", "c"])

    def test_add_without_any_line_goes_before_the_first_section(self):
        self.npmrc.write_bytes(b"\xef\xbb\xbf# mio\r\nregistry=https://x\r\n[otra]\r\nallow-scripts=no\r\n")
        result = allow_list.change(["a", "b"], [], str(self.npmrc))
        self.assertEqual(result, ["a", "b"])
        self.assertEqual(self.npmrc.read_bytes(),
                         b"\xef\xbb\xbf# mio\r\nregistry=https://x\r\nallow-scripts=a,b\r\n[otra]\r\n")
        self.assertEqual(allow_list.read(str(self.npmrc)), ["a", "b"])

    def test_remove_takes_out_the_name_and_its_versions_like_before(self):
        self.npmrc.write_text("allow-scripts=a,sharp,sharp@1.2.3,sharp-tools,@x/y,@x/y@1.0.0,b@2\n# nota\n",
                              encoding="utf-8")
        result = allow_list.change([], ["sharp", "@x/y"], str(self.npmrc))
        self.assertEqual(result, ["a", "sharp-tools", "b@2"])
        self.assertEqual(self.npmrc.read_text("utf-8"), "allow-scripts=a,sharp-tools,b@2\n# nota\n")
        self.assertEqual(allow_list.read(str(self.npmrc)), result)

    def test_remove_with_a_version_only_takes_out_that_version(self):
        self.npmrc.write_text("allow-scripts=sharp,sharp@1.2.3,sharp@2.0.0\n", encoding="utf-8")
        self.assertEqual(allow_list.change([], ["sharp@1.2.3"], str(self.npmrc)), ["sharp", "sharp@2.0.0"])
        self.assertEqual(self.npmrc.read_text("utf-8"), "allow-scripts=sharp,sharp@2.0.0\n")

    def test_remove_that_is_not_there_leaves_the_file_alone(self):
        original = b"allow-scripts=a,sharp\n# nota\n"
        self.npmrc.write_bytes(original)
        with mock.patch.object(allow_list.os, "replace") as replace:
            result = allow_list.change([], ["no-esta"], str(self.npmrc))
        self.assertEqual(result, ["a", "sharp"])
        self.assertEqual(self.npmrc.read_bytes(), original)
        replace.assert_not_called()

    def test_removing_the_last_one_takes_out_our_line(self):
        self.npmrc.write_text("allow-scripts=a\nmin-release-age=7\n", encoding="utf-8")
        self.assertEqual(allow_list.change([], ["a"], str(self.npmrc)), [])
        self.assertEqual(self.npmrc.read_text("utf-8"), "min-release-age=7\n")
        self.npmrc.write_text("allow-scripts=a\n", encoding="utf-8")
        self.assertEqual(allow_list.change([], ["a"], str(self.npmrc)), [])
        self.assertEqual(self.npmrc.read_bytes(), b"")

    def test_add_on_a_missing_file_without_names_creates_nothing(self):
        self.assertEqual(allow_list.change([], [], str(self.npmrc)), [])
        self.assertFalse(self.npmrc.exists())
        self.assertEqual(allow_list.change([], ["a"], str(self.npmrc)), [])
        self.assertFalse(self.npmrc.exists())

    def test_it_keeps_the_permissions_of_the_file(self):
        self.npmrc.write_text("allow-scripts=a\n", encoding="utf-8")
        os.chmod(self.npmrc, 0o640)
        allow_list.change(["b"], [], str(self.npmrc))
        self.assertEqual(stat.S_IMODE(self.npmrc.stat().st_mode), 0o640)

    def test_bad_names_are_refused_and_nothing_changes(self):
        original = b"allow-scripts=sharp\n"
        self.npmrc.write_bytes(original)
        bad = ("", " ", "a b", "a,b", "*", "sharp@*", "@scope", "@scope/", "sharp@", "sharp@1 2", "-sharp",
               ".sharp", "sharp\n", "sharp\t", "${X}", "sharp#x", "sharp;x", "\u00f1and\u00fa", "a" * 215,
               "sharp@1.2.3 || 1.2.4")
        for name in bad:
            for add, remove in (([name], []), ([], [name])):
                with self.subTest(name=name, add=bool(add)):
                    with self.assertRaises(ValueError):
                        allow_list.change(add, remove, str(self.npmrc))
                    self.assertEqual(self.npmrc.read_bytes(), original)
        self.assertEqual(allow_list.read(str(self.npmrc)), ["sharp"])

    def test_good_names_are_accepted(self):
        for name in ("sharp", "esbuild", "@x/y", "@x/y@1.0.0", "a@1.2.3-beta.1", "a@^1.2.0", "a@>=1.0.0", "a@~2",
                     "a_b", "a.b", "a-b", "A1"):
            with self.subTest(name=name):
                self.npmrc.unlink(missing_ok=True)
                self.assertEqual(allow_list.change([name], [], str(self.npmrc)), [name])

    def test_a_file_that_is_not_understood_does_not_change(self):
        for text in (b"allow-scripts=${LIST}\n", b'allow-scripts="a\n', b"allow-scripts=a\\,b\n"):
            with self.subTest(text=text):
                self.npmrc.write_bytes(text)
                with self.assertRaises(ValueError):
                    allow_list.change(["c"], [], str(self.npmrc))
                self.assertEqual(self.npmrc.read_bytes(), text)


if __name__ == "__main__":
    unittest.main()
