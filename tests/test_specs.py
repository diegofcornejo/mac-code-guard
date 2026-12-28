"""Pruebas de src/npm-guard/specs.py: qué pide un package.json, y qué versiones cumplen un rango."""
import sys
import time
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent / "src"
sys.path[:0] = [str(SOURCE / "npm-guard"), str(SOURCE / "lib")]

from specs import (  # noqa: E402
    Spec, folders_in, is_older, is_tag, lowest, repository_of, revision_of, satisfies, understand, without_typed_password,
)


class RangeTest(unittest.TestCase):
    def test_ranges(self):
        for wanted, yes, no in (
            ("^1.2.3", "1.2.3 1.9.0", "1.2.2 2.0.0 2.0.0-beta 1.5.0-beta"), ("^0.2.3", "0.2.3 0.2.9", "0.3.0 0.2.2"),
            ("^0.0.3", "0.0.3", "0.0.4 0.0.2"), ("^0", "0.9.9", "1.0.0"), ("^0.0", "0.0.9", "0.1.0"), ("^1", "1.0.0 1.9.9", "2.0.0"),
            ("~1.2.3", "1.2.3 1.2.9", "1.3.0 1.2.2"), ("~1", "1.9.9", "2.0.0"), ("~>1.2", "1.2.9", "1.3.0"),
            ("1.2.3", "1.2.3 v1.2.3 1.2.3+x", "1.2.4 1.2.3-beta"), ("=v1.2.3", "1.2.3", "1.2.4"), ("1", "1.9.9", "2.0.0 0.9.9"),
            ("1.x", "1.2.3", "2.0.0"), ("1.2.*", "1.2.9", "1.3.0"), ("*", "0.0.1 9.9.9", "1.0.0-beta"), ("", "1.0.0", "1.0.0-beta"),
            (">1", "2.0.0", "1.9.9"), (">1.2", "1.3.0", "1.2.9"), (">1.2.3", "1.2.4", "1.2.3"), (">=1.2", "1.2.0 9.0.0", "1.1.9"),
            ("<2", "1.9.9", "2.0.0 2.0.0-beta"), ("<=1.2", "1.2.9", "1.3.0"), ("<=1.2.3", "1.2.3", "1.2.4"), (">*", "", "1.0.0"),
            (">=1.2.0 <1.5.0", "1.2.0 1.4.9", "1.5.0 1.1.9"), (">= 1.2.0  < 1.5.0", "1.4.9", "1.5.0"), ("^ 1.2", "1.9.0", "2.0.0"),
            (">= v1.2", "1.2.0", "1.1.0"), ("1.x.x", "1.9.9", "2.0.0"), ("x", "9.9.9", ""), ("\t^1\t", "1.2.3", "2.0.0"),
            ("1.2.3 - 2.3", "1.2.3 2.3.9", "1.2.2 2.4.0"), ("1.2 - 2", "1.2.0 2.9.9", "3.0.0"),
            ("^1 || ^3", "1.0.0 3.5.0", "2.0.0 4.0.0"), ("^1||>=3.0.0 <3.1", "3.0.9", "3.1.0"),
            ("^1.2.3-beta.2", "1.2.3-beta.10 1.2.3 1.3.0", "1.2.3-beta.1 1.3.0-beta"), (">=1.0.0-alpha", "1.0.0-beta", "1.0.1-beta"),
            ("1.0.0-beta", "1.0.0-beta", "1.0.0"),
        ):
            for versions, result in ((yes, True), (no, False)):
                for version in versions.split():
                    with self.subTest(wanted=wanted, version=version):
                        self.assertIs(satisfies(version, wanted), result)

    def test_lowest_of_a_range(self):
        """Solo si todas las que cumplen son de la misma grande, y ninguna es de prueba."""
        for text, wanted in (
            ("4", (4, 0)), ("4.x", (4, 0)), ("^4", (4, 0)), ("^4.12.3", (4, 12)), ("~4.12", (4, 12)), ("4.12.0", (4, 12)),
            ("4.12.0+sha224.aB0", (4, 12)), (">=4.10 <5", (4, 10)), ("4.10 - 4", (4, 10)), ("^4.12 || ~4.3", (4, 3)),
            ("=4.2", (4, 2)), ("^0.27", (0, 27)),
            ("*", None), ("", None), (">=4", None), ("<5", None), ("^3 || ^4", None), ("4 - 5", None), (">=4 <5.0.0", None),
            ("4.0.0-rc.1", None), ("^4.0.0-rc.1", None), ("latest", None), ("https://a.example", None), ("x!", None),
            (">=5 <4", None),
        ):
            with self.subTest(text=text):
                self.assertEqual(lowest(text), wanted)

    def test_older_than_a_range(self):
        """Más vieja que la primera que cumple. Una más nueva, o una que falta en el medio, no."""
        for wanted, older, others in (
            ("^2.0.0", "1.9.9 0.1.0 2.0.0-rc.1", "2.0.0 2.5.0 3.0.0 3.0.0-beta.1 2.1.0-beta"), ("2.1.0", "2.0.9", "2.1.0 2.1.1 9.0.0"),
            ("~1.2", "1.1.9", "1.2.0 1.3.0"), ("1.x", "0.9.9", "1.0.0 2.0.0"), (">1.2.3", "1.2.3 1.0.0", "1.2.4 2.0.0"),
            (">1.2", "1.2.9", "1.3.0"), (">=1.2 <1.5", "1.1.0", "1.2.0 1.5.0"), ("1.2 - 2", "1.1.9", "1.2.0 3.0.0"),
            ("^1 || ^3", "0.9.9", "1.0.0 2.0.0 3.0.0 4.0.0"), ("^3||^1", "0.9.9", "1.0.0 2.0.0"), (">=1 >=2", "1.5.0", "2.0.0"),
            ("^1.2.3-beta.2", "1.2.3-beta.1 1.2.3-alpha 1.2.2", "1.2.3-beta.10 1.2.3 1.3.0-beta"),
            *((anything, "", "0.0.1 0.0.0-a 9.9.9 1.0.0-beta") for anything in ("*", "", "x", "X", "<2", "<=1.2", "^3 || *")),
        ):
            for versions, result in ((older, True), (others, False)):
                for version in versions.split():
                    with self.subTest(wanted=wanted, version=version):
                        self.assertIs(is_older(version, wanted), result)
        for version, wanted in (("1.0.0", "latest"), ("1.0.0", "^1 || a b"), ("1.0.0", "1.x.3"), ("latest", "^1"), ("", "*")):
            self.assertIsNone(is_older(version, wanted), (version, wanted))

    def test_what_is_not_a_range(self):
        for text in ("latest", "vnext", "1.2.3.4", ">=1.0.0<2", "^", ">=1, <2", "1 2 x!", "a || b", "9" * 20, "1 " * 2000, "^^1"):
            with self.subTest(text=text[:20]):
                self.assertIsNone(satisfies("1.0.0", text))
        # Estas npm las lee de una forma que no se ve: «^v 1.0.5» es solo la 1.0.5
        for text in ("^v 1.0.5", ">=v 1.0.5", "^ v 1.0.5", "^=v 1.0.5", "v 1.0.5", "= v 1.0.5", "^=1.0.5", "==1.0.5", "> =1", "< =1.0.5", "1.x.3",
                     "^1.x.3", "*.1", "*.*.1", "1.x.x-beta", "1.0.5beta", "1.0.0 - 1.x.3", "^1 || v 1", "1.0.0\x1f", "^1\xa0"):
            with self.subTest(text=text):
                self.assertIsNone(satisfies("1.0.5", text))
        self.assertIs(satisfies("latest", "^1"), False)  # sin versión no se sabe, y no cuenta como que cumple
        self.assertIs(satisfies("", "*"), False)

    def test_tags(self):
        for text, wanted in (("latest", True), ("next-14", True), ("vnext", True), ("v1.2.3.4", False), ("1.x.3", False), ("11.10.", False),
                             ("x.1", False), ("X", False), ("^v 1.0.5", False), ("", False), ("año", False), ("xenon", True),
                             ("next", True), ("beta", True), ("canary", True), ("vv1.0.5", False), ("vvv1.0.5", False), ("vv1.0", False),
                             ("vv1.0.x", False), ("vv1.0.x-0", False), ("vx", False), ("vX.1", False), ("v*", False), ("vv*", False),
                             ("V1.0.5", False), ("x1.0", False), ("x*", False), ("experimental", True), ("vv", True)):
            with self.subTest(text=text):
                self.assertIs(is_tag(text), wanted)

    def test_hostile_text_takes_time_in_proportion(self):
        start = time.process_time()
        for text in (" " * 1990 + "x!", "1 ||" * 490, "^" * 1990, "1.2.3-" + "a-" * 900, "v" * 1990, "=" * 1990, "1 - " * 490):
            satisfies("1.0.0", text)
            understand("a", text)
        self.assertLess(time.process_time() - start, 1)


class SpecTest(unittest.TestCase):
    def test_forms(self):
        """Solo son conocidas las de esta lista: cualquier otra es «unknown», y quien la muestra lo dice."""
        for kind, texts in (
            ("folder", ("file:evil", "file:/./evil", "file:///./evil", "file:/../repo/evil", "file:%65vil", "evil/", "./evil", "../evil", ".",
                        "~/evil", "/evil", "FILE:evil", "file:", "link:evil", "portal:evil", "a/b/c", " ./evil", "workspace:./evil",
                        "workspace:../evil", "link:evil.tgz", "evil/.", "evil/..")),
            ("archive", ("file:x.tgz", "./x.tar.gz", "x.tar", "file:X.TGZ")),
            ("git", ("u/r", "u/r#v1", "u/r.tgz", "github:u/r", "git+ssh://git@github.com/u/r.git", "git://x/y", "git@github.com:u/r.git", "gist:abc",
                     "ssh://git@x/y", "GitHub:u/r", "git+file:///x/y", "user@malo.example:u/r")),
            ("web", ("https://malo.example/x.tgz", "http://malo.example/x", "HTTPS://x/y")),
            ("workspace", ("workspace:*", "workspace:^1", "workspace:")), ("catalog", ("catalog:", "catalog:react18")),
            ("unknown", ("jsr:@a/b", "C:evil", "patch:x", "evil:x", "a b", "a:b", "npm:https://x/y", "npm:a@npm:b", "npm:1.0.0",
                         "npm:", "npm:./x", "npm:@a", "?", "a\\b", "x@y", "npm:a@file:x", "npm:a@u/r", "ñ", "$x", "npm:" * 9000 + "a@1", "npm:a@" * 9000 + "1")),
        ):
            for text in texts:
                with self.subTest(text=text[:40]):
                    self.assertEqual(understand("x", text).kind, kind)

    def test_git_address_with_a_password(self):
        """Con git+ssh, npm puede pasársela a git de otra manera, y él se conecta a lo que está antes de los dos puntos."""
        for text in (
            "git+ssh://malo.example:x@x.example/u/r.git#abc", "git+ssh://git@malo.example:x@x.example/r",
            "git+ssh://malo.example:@x.example/r",
            "git+ssh://malo.example:22@x.example/r", "git+ssh://malo.example:x@x.example:22/r",
            "GIT+SSH://malo.example:x@x.example/r",
            "git+ssh://malo.example:x@github.com.x.example/u/r", "git+ssh://malo.example:x@github.com/u/r/x",
            "git+ssh://malo.example:x@github.com/../r",
            "git+ssh://malo.example:x@github.com/u/r#%zz", "git+ssh://malo.example:x@github.com:22/u/r",
            "git+ssh://malo.example:x@GitHub.com/u/r", " git+ssh://malo.example:x@x.example/r",
            # Con los dos puntos después de una barra, para git es una carpeta
            "git+ssh://git@x.example/u:x/r.git", "GIT+SSH://x.example/u/r:x#abc", "git+ssh://git@x.example/u:x@y/r",
        ):
            with self.subTest(text=text):
                self.assertEqual((understand("x", text).kind, repository_of(text), revision_of(text)), ("unknown", "", ""))
        for text, repository in (
            ("git+https://ana:clave@x.example/u/r.git#abc", "x.example/u/r"),
            ("git+ssh://git@x.example/u/r.git", "x.example/u/r"),
            ("git+ssh://git@x.example:22/u/r.git", "x.example:22/u/r"), ("git+ssh://git@x.example:u/r.git", "x.example/u/r"),
            ("git+ssh://git@x.example/u/r.git#semver:^1", "x.example/u/r"),
            ("git+ssh://git@x.example:v3/o/p/r", "x.example/v3/o/p/r"),
            ("git+ssh://ana:clave@github.com/u/r.git#abc", "github.com/u/r"),
            ("git+ssh://ana:clave@www.gitlab.com/u/r", "www.gitlab.com/u/r"),
            ("ssh://ana:clave@x.example/r", "x.example/r"), ("git://ana:clave@x.example/r", "x.example/r"),
        ):
            with self.subTest(text=text):
                self.assertEqual((understand("x", text).kind, repository_of(text)), ("git", repository))

    def test_what_someone_typed_without_its_password(self):
        for text, wanted in (
            ("https://ana:CLAVE@h.example/x", "https://@h.example/x"),
            ("x@https://CLAVE@h.example/x", "x@https://@h.example/x"),
            ("git+ssh://ana:CLAVE@h.example/x.git", "git+ssh://@h.example/x.git"), ("//ana:CLAVE@h.example", "//@h.example"),
            ("https://ana:CL@VE@h.example/x", "https://@h.example/x"), ("https://ana%3ACLAVE@h.example", "https://@h.example"),
            ("https://ana:CLA/VE@h.example/x", "https://@h.example/x"), ("https://ana:CLA VE@h.example", "https://@h.example"),
            # Sin las dos barras, o con una sola, como queda al unirla a una carpeta
            ("https:/ana:CLAVE@h.example/x", "https:/@h.example/x"), ("/p/https:/ana:CLAVE@h.example", "/p/https:/@h.example"),
            ("https:ana:CLAVE@h.example/x", "https:@h.example/x"), ("HTTPS:\\\\ana:CLAVE@h.example", "HTTPS:\\\\@h.example"),
            ("ana:CLAVE@h.example/x", "@h.example/x"), ("x@ana:CLAVE@h.example/x", "x@@h.example/x"),
            ("@a/x@ana:CL@VE@h.example/x", "@a/x@@h.example/x"), ("create-ana:CLAVE@h.example/x", "@h.example/x"),
            ("x@npm:ana:CLAVE@h.example/x", "x@npm:@h.example/x"), ("--x=ana:CLAVE@h.example", "--x=@h.example"),
            ("x@patch:x@https%3A%2F%2Fana%3ACLAVE%40h.example%2Fx#./a", "x@patch:x@https://@h.example/x#./a"),
            # De lo que sigue a ? quedan los nombres. De lo que sigue a #, todo menos lo que puede ser una clave
            ("https://h.example/x.tgz?token=CLAVE", "https://h.example/x.tgz?token=…"),
            ("x@https://h.example/x.tgz?a=CLAVE&b=CLAVE=;c=#v1", "x@https://h.example/x.tgz?a=…&b=…;c=…#v1"),
            ("https://h.example/x?CLAVE", "https://h.example/x?…"),
            ("https://h.example/x?&a=CLAVE?x", "https://h.example/x?&a=…"),
            ("https://h.example/x#access_token=CLAVE", "https://h.example/x#access_token=…"),
            ("git+ssh://git@h.example/x.git#commit=abc&key=CLAVE", "git+ssh://@h.example/x.git#commit=abc&key=…"),
            ("https://h.example/x#abc?token=CLAVE", "https://h.example/x#abc?token=…"),
            ("https://h.example/x#token=CL?CLAVE#CLAVE", "https://h.example/x#token=…"),
            ("https://h.example/x#Commit=CLAVE", "https://h.example/x#Commit=…"),
            ("https://ana:CLAVE@h.example/x?token=CLAVE", "https://@h.example/x?token=…"),
            ("x@patch:x@https%3A%2F%2Fh.example%2Fx%3Ftoken%3DCLAVE#./a", "x@patch:x@https://h.example/x?token=…#./a"),
            # También si esos signos vienen codificados
            ("https://h.example/x.tgz%3Ftoken=CLAVE", "https://h.example/x.tgz%3Ftoken=…"),
            ("https://h.example/x.tgz%3ftoken%3DCLAVE%26b=1&c=CLAVE", "https://h.example/x.tgz%3f…&c=…"),
            ("https://h.example/x%23access_token=CLAVE", "https://h.example/x%23access_token=…"),
            ("https://h.example/x%23CLAVE", "https://h.example/x%23…"),
            ("https://h.example/x?a=b%23CLAVE", "https://h.example/x?a=…"),
            ("https://h.example/x%3Fa=CLAVE?CLAVE#v1", "https://h.example/x%3Fa=…#v1"),
            ("https://h.example/x#access_token%3DCLAVE", "https://h.example/x#access_token%3D…"),
            ("https://h.example/x#a%26key%3dCLAVE", "https://h.example/x#a%26key%3d…"),
            ("https://h.example/x.git#commit=abc%3Ftoken=CLAVE", "https://h.example/x.git#commit=abc%3Ftoken=…"),
            # Lo que no tiene una queda igual
            *((same, same) for same in (
                "x", "x@^1", "@a/x@1.0.0", "x@npm:react@^1", "x@npm:@a/b@^1", "x@workspace:^", "x@jsr:@a/b@1", "x@>=1 <2", "",
                "github:ana/x", "git@github.com:ana/x.git", "https://h.example:8080/@a/x@1", "https://h.example/x@1.tgz",
                "./a@b", "/p/node_modules/.pnpm/a@1.0.0/x", "x@patch:x@npm:1.0.0#./a.patch", "file:../x@1",
                "https://h.example/a:b", "github:a/x#main", "a/x#semver:^1.0", "https://h.example/x.git#v1.0.0",
                "https://h.example/x.git#semver=^1", "https://h.example/x#commit=abc&workspace=@a/b", "a/x#head=a/b&cwd=c",
                "a/x#path:/b&tag=1", "https://h.example/x?", "https://h.example/x#", "https://h.example/@a%2Fx/-/x.tgz")),
        ):
            with self.subTest(text=text):
                self.assertEqual(without_typed_password(text), wanted)
        start = time.process_time()
        for text in ("https:" * 330, "https:" * 330 + "/@", "a:" * 990 + "/@", "//a:" * 490, "//a" * 660 + "/@", "a@a:" * 490,
                     "https:" * 100_000 + "@", "x@https://ana:CLAVE" + "a" * 5000 + "@h.example", "x?CLAVE" + "a" * 5000,
                     "x#CLAVE" + "a" * 5000, "?" * 1990, "#a=" * 660, "?a=" * 660, "?" + "&" * 1990, "#" + "a=&" * 660,
                     "x%3FCLAVE" + "a" * 5000, "x%23CLAVE" + "a" * 5000, "%3F" * 660, "#" + "%23" * 660, "#" + "%3Fa" * 490):
            with self.subTest(text=text[:20], size=len(text)):
                self.assertNotIn("CLAVE", without_typed_password(text))
        self.assertLess(time.process_time() - start, 1)

    def test_package_that_is_downloaded(self):
        for text, name, wanted in (
            ("^1", "x", "^1"), ("", "x", ""), ("latest", "x", "latest"), (" 1.0.0 ", "x", "1.0.0"), ("npm:real", "real", ""),
            ("npm:real@^1", "real", "^1"), ("npm:@s/real@next", "@s/real", "next"), ("npm:@s/real", "@s/real", ""), ("NPM:real@1", "real", "1"),
        ):
            with self.subTest(text=text):
                self.assertEqual(understand("x", text), Spec("registry", name, wanted))

    def test_repository_of_an_address(self):
        """El mismo, escrito como lo escribe cada gestor, sin la versión ni la contraseña."""
        for wanted, texts in (
            ("github.com/u/r", (
                "u/r", "u/r#v1", "U/R", "github:u/r", "GitHub:u/r#semver:^1", "github:ana:clave@u/r", "git@github.com:u/r.git", "git://github.com/u/r",
                "git+ssh://git@github.com/u/r.git#abc", "git+https://ana:clave@github.com/u/r.git", "https://github.com/u/r.git",
                "ssh://git@github.com:u/r.git", "https://codeload.github.com/u/r/tar.gz/abc", "https://www.github.com/u/r/archive/v1.tar.gz",
                "https://github.com/u/r/releases/download/v1/x.tgz", "https://raw.githubusercontent.com/u/r/main/x.tgz", "git+git@github.com:u/r.git")),
            ("gitlab.com/g/s/r", ("gitlab:g/s/r", "https://gitlab.com/g/s/r.git", "https://gitlab.com/g/s/r/-/archive/v1/r-v1.tar.gz",
                                  "https://gitlab.com/api/v4/projects/g%2Fs%2Fr/repository/archive.tar.gz?ref=abc")),
            ("bitbucket.org/u/r", ("bitbucket:u/r", "https://bitbucket.org/u/r/get/abc.tar.gz", "git+ssh://git@bitbucket.org:u/r.git")),
            ("gist.github.com/abc", ("gist:abc", "gist:u/abc#1", "git+https://gist.github.com/abc.git")),
            ("x.example:2222/r", ("ssh://git@x.example:2222/r.git", "git+ssh://x.example:2222/r")), ("x.example/U/r", ("git@x.example:U/r.git",)),
            ("", ("^1", "file:x", "https://malo.example/x.tgz", "https://malo.example/github.com/u/r", "npm:a", "")),
        ):
            for text in texts:
                with self.subTest(text=text):
                    self.assertEqual(repository_of(text), wanted)

    def test_revision_of_an_address(self):
        for text, wanted in (
            ("u/r#v1", "v1"), ("u/r", ""), ("git+ssh://git@github.com/u/r.git#abc", "abc"), ("https://x.example/a.tgz#abc", ""), ("^1", ""),
            ("https://codeload.github.com/u/r/tar.gz/abc", "https://codeload.github.com/u/r/tar.gz/abc"), ("git+https://x.example/r.git", ""),
        ):
            with self.subTest(text=text):
                self.assertEqual(revision_of(text), wanted)

    def test_address_that_only_looks_like_the_same_repository(self):
        for text in (
            "github:evil/r", "u/r2", "https://codeload.github.com/u/r/tar.gz/../../../evil/r/tar.gz/abc", "https://github.com/u/r/%2e%2e/%2E%2e/evil/r",
            "https://github.com/u/r/..\\..\\evil/r", "https://github.com/u/r/.\t./.\t./evil/r", "https://github.com:444/u/r", "https://gitlab.com/u/r",
            "https://github.com.evil.example/u/r", "https://github.com@evil.example/u/r", "git@evil.example:github.com/u/r", "gist:u/r",
            "https://github.com/u%2f..%2fevil/r", "git+file:///github.com/u/r",
        ):
            with self.subTest(text=text):
                self.assertNotEqual(repository_of(text), "github.com/u/r")

    def test_long_address_takes_time_in_proportion(self):
        size = 60_000
        tails = ("/" * size, "/" * size + "x", "a/" * (size // 2), "a//" * (size // 3), "/-" * (size // 2) + "x",
                 "/repository" * (size // 11), "api/v4/projects/" * (size // 16), "a" * size, ".git/" * (size // 5) + "x")
        for text in (":" * size, "a:" * size, "a:" + "@" * size, "a:b@github.com/u/r#" + "%" * size):
            start = time.process_time()
            repository_of(f"git+ssh://{text}")
            self.assertLess(time.process_time() - start, 0.5)
        for host in ("gitlab.com", "github.com", "bitbucket.org", "gist.github.com", "x.example"):
            for tail in tails:
                with self.subTest(host=host, tail=tail[:20]):
                    start = time.process_time()
                    repository_of(f"git+https://{host}/{tail}")
                    self.assertLess(time.process_time() - start, 0.5)

    def test_repository_of_an_odd_address_of_gitlab(self):
        """Llega hasta el primer /-/ o /repository/ que tenga algo antes."""
        for path, wanted in (
            ("g/s/r/-/archive/v1/-/x", "g/s/r"), ("g/repository/-/x", "g"), ("g/-/repository/x", "g"), ("g/-x/r", "g/-x/r"),
            ("g/r/-", "g/r/-"), ("/-/x", "/-/x"), ("//-/x", ""), ("-/x/-/y", "-/x"), ("repository/x", "repository/x"),
            ("api/v4/projects/1/repository/x", "1"), ("api/v4/projects/1/x", "api/v4/projects/1/x"),
            ("api/v4/projects//-/x", "api/v4/projects"), ("api/v4/projects/-/x", "api/v4/projects"),
            ("api/v4/projects//repository/x", "api/v4/projects"),
        ):
            with self.subTest(path=path):
                self.assertEqual(repository_of(f"https://gitlab.com/{path}"), f"gitlab.com/{wanted}".rstrip("/"))

    def test_folders_that_a_text_can_name(self):
        for text, wanted in (
            ("file:/./evil", "./evil"), ("file:///./evil", "./evil"), ("file:/../repo/evil", "../repo/evil"), ("file:%65vil", "evil"),
            ("file:%65vil", "%65vil"), ("evil/", "evil/"), ("file:~/evil", "~/evil"), ("file:/~/evil", "~/evil"), ("file://evil", "evil"),
            ("file:///x/evil", "/x/evil"), ("FILE:evil", "evil"), ("FILE:evil", "FILE:evil"), ("file:evil#x", "evil"), ("file:evil?x", "evil"),
            (" ./evil ", "./evil"), ("link:../evil", "../evil"), ("workspace:./evil", "./evil"),
        ):
            with self.subTest(text=text):
                self.assertIn(wanted, folders_in(text))


if __name__ == "__main__":
    unittest.main()
