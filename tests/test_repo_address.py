"""Pruebas de src/repos/address.py: qué repositorio nombra una dirección, que puede ser de un atacante."""
import sys
import time
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent / "src"
sys.path.insert(0, str(SOURCE / "repos"))

from address import Address, Refused, pick_branch, understand  # noqa: E402

GOOD = {
    "https://github.com/alguien/prueba": ("github.com", "alguien", "prueba", "", False),
    "  https://GitHub.com/Alguien/Prueba.git/ ": ("github.com", "Alguien", "Prueba", "", False),
    "github.com/alguien/prueba": ("github.com", "alguien", "prueba", "", False),
    "git@gitlab.com:grupo/sub/prueba.git": ("gitlab.com", "grupo/sub", "prueba", "", True),
    "ssh://git@github.com/alguien/prueba.git": ("github.com", "alguien", "prueba", "", True),
    "https://github.com/alguien/prueba/tree/rama/x": ("github.com", "alguien", "prueba", "rama/x", False),
    "https://gitlab.com/a/b/-/tree/main": ("gitlab.com", "a", "b", "main", False),
    "https://bitbucket.org/a/b/src/main/": ("bitbucket.org", "a", "b", "main", False),
    "https://github.com/alguien/prueba?tab=readme#inicio": ("github.com", "alguien", "prueba", "", False),
    # Otras formas de escribir lo mismo
    "HTTPS://github.com/a/b\r\n": ("github.com", "a", "b", "", False),
    "git@GitHub.com:a/b": ("github.com", "a", "b", "", True),
    "https://github.com/a/b.git?x=1": ("github.com", "a", "b", "", False),
    "https://github.com/a/.github": ("github.com", "a", ".github", "", False),
    "https://github.com/a/b.js_2-x": ("github.com", "a", "b.js_2-x", "", False),
    # Con www. es el mismo sitio, y valen las mismas reglas
    "https://www.github.com/a/b/tree/main": ("github.com", "a", "b", "main", False),
    # Páginas de una rama
    "https://github.com/a/b.git/tree/main": ("github.com", "a", "b", "main", False),
    "https://github.com/a/b/blob/main/docs/x.md?plain=1#L3": ("github.com", "a", "b", "main/docs/x.md", False),
    "https://github.com/a/b/tree/renovate/@types-node+x": ("github.com", "a", "b", "renovate/@types-node+x", False),
    "https://gitlab.com/a/b/c/d/-/blob/main/x.py?ref_type=heads": ("gitlab.com", "a/b/c", "d", "main/x.py", False),
    # Otros servidores
    "https://git.prueba.example/Equipo/sub/b.git": ("git.prueba.example", "Equipo/sub", "b", "", False),
    "ssh://git@git.prueba.example/a/b": ("git.prueba.example", "a", "b", "", True),
    # Lo que va después de los dos puntos no es un puerto: para git, ahí ya empieza el camino
    "git@gitlab.com:22/prueba": ("gitlab.com", "22", "prueba", "", True),
    # Se parecen a otro sitio, y se dicen como son
    "https://xn--gthub-n4a.example/a/b": ("xn--gthub-n4a.example", "a", "b", "", False),
    "https://github.com.malo.example/a/b": ("github.com.malo.example", "a", "b", "", False),
    "git@malo.example:github.com/a/b": ("malo.example", "github.com/a", "b", "", True),
    "https://github.com/a/b?x=@malo.example/c/d": ("github.com", "a", "b", "", False),
    "github.com/a/b#https://malo.example/c/d": ("github.com", "a", "b", "", False),
    "github.com/a/b?x=git@malo.example:c/d": ("github.com", "a", "b", "", False),
}
BAD = [
    "http://github.com/a/b", "git://github.com/a/b", "file:///etc", "ext::sh -c id", "--upload-pack=id", "/tmp/x", "",
    "https://usuario:clave@github.com/a/b", "https://token@github.com/a/b", "https://github.com/a", "https://github.com/a/..",
    "https://github.com/a/b\nhttps://x.com/c/d", "https://127.0.0.1/a/b", "https://localhost/a/b", "https://gıthub.com/a/b",
    "https://github.com:22x/a/b", "https://github.com/a/-b", "x" * 3000,
]
# Lo que tiene que decir la negativa, y las direcciones que la reciben
REFUSED = {
    "demasiado larga": ["https://github.com/a/" + "b" * 3000, " " * 3000 + "https://github.com/a/b"],
    "espacios o letras": [
        "https://github.com/a/b\thttps://x.example", "https://github.com/a/b\0", "https://github.com/a/b\x1b[2J",
        "\x85https://github.com/a/b", "https://github.com/a/\u202eb", "https://github.com/a/b\u200b",
        "https://github.com/\u0430/b", "https://github\u3002com/a/b", "git clone https://github.com/a/b",
        "https://github.com/a/b --upload-pack=id",
    ],
    "no empieza por https:// ni por git@": [
        "http://github.com/a/b", "git+ssh://git@github.com/a/b", "git+https://github.com/a/b", "ftp://github.com/a/b",
        "javascript://github.com/a/b", "file://github.com/a/b", "ext://github.com/a/b", "ssh://github.com/a/b",
    ],
    "el nombre de un servidor": [
        "", "/tmp/x", "./a/b", "../a/b", "~/a/b", "alguien/prueba", "ext::sh", "fd::17/a/b", "C:\\a\\b", "https://",
        "https:///a/b", "https:/github.com/a/b", "https://localhost/a/b", "https://a.localhost/a/b", "https://127.1/a/b",
        "https://0x7f.0.0.1/a/b", "https://2130706433/a/b", "https://[::1]/a/b", "git@[::1]:a/b", "https://github.com./a/b",
        "https://.github.com/a/b", "https://github..com/a/b", "https://-x.example/a/b", "https://x-.example/a/b",
        "https://git_hub.example/a/b", "https://malo.example\\.github.com/a/b", "https://malo.example%2f.github.com/a/b",
        "https://" + "a" * 64 + ".example/a/b", "https://" + "a." * 130 + "example/a/b", "ssh://git@-oProxyCommand=id/a/b",
        "git@-oProxyCommand=id:a/b", "git@:a/b", "https://$(id).example/a/b", "https://*.example/a/b",
    ],
    "datos de una cuenta": [
        "https://git@github.com/a/b", "https://@github.com/a/b", "https://github.com@malo.example/a/b",
        "https://malo.example\\@github.com/a/b", "https://a@b@github.com/a/b", "https://github.com:x@malo.example/a/b",
        "ssh://root@github.com/a/b", "ssh://git:x@github.com/a/b", "ssh://Git@github.com/a/b", "root@github.com:a/b",
        "-oProxyCommand=id@github.com:a/b", "@github.com:a/b", "git@github.com@malo.example:a/b", "usuario:x@github.com/a/b",
    ],
    "«:» después del servidor": [
        "https://github.com:443/a/b", "https://github.com:/a/b", "github.com:22/a/b", "ssh://git@github.com:22/a/b",
        "github.com:a/b", "https://git.prueba.example:8443/a/b",
    ],
    "un dueño y un nombre de repositorio válidos": [
        "https://github.com", "https://github.com/", "https://github.com?@malo.example/a/b",
        "https://github.com#@malo.example/a/b", "github.com/a/", "https://gitlab.com/a", "https://github.com//a/b",
        "https://gitlab.com/a//b", "git@github.com:/a/b", "git@github.com:~/b", "git@github.com:a", "https://github.com/./b",
        "https://github.com/../b", "https://github.com/a/.", "https://gitlab.com/a/../b/c", "https://gitlab.com/a/./b",
        "https://github.com/-a/b", "https://gitlab.com/a/-b/c", "https://gitlab.com/a/b/-", "https://github.com/a/%2e%2e",
        "https://github.com/a%2fb/c", "https://github.com/a/b\\..\\c", "https://github.com/a/$(id)",
        "https://github.com/a/b;id", "https://github.com/a/b@c", "git@github.com:a/b?x#y", "git@github.com:22:a/b",
        "ssh://git@github.com/a/b?x#y",
        # Sin el .git del final no puede quedar otro: clonado, una carpeta «.git» sería la configuración de git de la de arriba
        "https://github.com/a/.git", "https://github.com/a/..git", "https://github.com/a/...git",
        "https://github.com/a/.git.git", "https://github.com/a/.GIT", "https://github.com/a/.GIT.git",
        "https://github.com/a/b.git.git", "https://gitlab.com/a/.git/b", "https://gitlab.com/a/b.git/c",
    ],
    "otra página": [
        "https://github.com/a/b/issues", "https://github.com/a/b/pull/3", "https://github.com/a/b/commit/abc",
        "https://github.com/a/b/releases/tag/v1", "https://github.com/a/b/raw/main/x", "https://github.com/a/b/tree",
        "https://github.com/a/b/tree/", "https://github.com/a/b//tree/main", "https://github.com/a/b/c",
        "https://github.com/a/b/-/tree/main", "https://github.com/a/b/TREE/main", "https://bitbucket.org/a/b/branch/main",
        "https://gitlab.com/a/b/-/merge_requests/3", "https://gitlab.com/a/b/-/tree", "https://gitlab.com/a/b/-//tree/main",
        "git@github.com:a/b/tree/main", "ssh://git@gitlab.com/a/b/-/tree/main",
    ],
    "una rama o una carpeta que no se entiende": [
        "https://github.com/a/b/tree/--upload-pack=id", "https://github.com/a/b/tree/-x", "https://github.com/a/b/tree/main/-x",
        "https://github.com/a/b/tree/main/../../x", "https://github.com/a/b/tree/..", "https://github.com/a/b/tree/main..x",
        "https://github.com/a/b/tree/./x", "https://github.com/a/b/tree//etc", "https://github.com/a/b/tree/main//x",
        "https://github.com/a/b/tree/%2e%2e/x", "https://github.com/a/b/tree/main%0a", "https://github.com/a/b/tree/main@{1}",
        "https://github.com/a/b/tree/main:x", "https://github.com/a/b/tree/main^", "https://github.com/a/b/tree/main~1",
        "https://github.com/a/b/tree/$(id)", "https://github.com/a/b/tree/a\\b", "https://github.com/a/b/tree/*",
        "https://gitlab.com/a/b/-/tree/x/-/y",
    ],
}


class UnderstandTest(unittest.TestCase):
    def test_good(self):
        for text, wanted in GOOD.items():
            with self.subTest(text=text):
                self.assertEqual(understand(text), wanted)

    def test_bad(self):
        for text in BAD:
            with self.subTest(text=text[:60]), self.assertRaises(Refused):
                understand(text)

    def test_refused_says_what_is_wrong_and_what_to_do(self):
        for reason, texts in REFUSED.items():
            for text in texts:
                with self.subTest(text=text[:60]):
                    with self.assertRaises(Refused) as caught:
                        understand(text)
                    said = str(caught.exception)
                    self.assertIn(reason, said)
                    self.assertRegex(said, r"\ALa dirección .+: copia la de la página principal del repositorio\.\Z")
                    self.assertNotIn(". ", said)
                    self.assertTrue(said.isprintable())

    def test_refused_does_not_repeat_the_address(self):
        for text in (
            "https://usuario:clave@github.com/a/b", "https://clave@github.com/a/b", "usuario:clave@github.com/a/b",
            "clave@github.com:a/b", "ssh://git:clave@github.com/a/b", "https://usuario:clave\x1b[2J@github.com/a/b",
            "https://usuario:cla/clave@github.com/a/b", "https://github.com:clave/a/b", "https://clave/a/b",
            "clave://github.com/a/b", "https://github.com/clave", "https://github.com/a/b/clave", "clave" * 600,
            "https://github.com/a/b/tree/clave@{1}", "https://github.com/a/-b?token=clave", "https://github.com/a/-b#clave",
        ):
            with self.subTest(text=text[:60]):
                with self.assertRaises(Refused) as caught:
                    understand(text)
                self.assertNotIn("clave", str(caught.exception))
                self.assertTrue(str(caught.exception).isprintable())

    def test_nothing_after_the_question_mark_is_kept(self):
        self.assertNotIn("clave", repr(understand("https://github.com/a/b/tree/main?token=clave#clave")))

    def test_hostile_text_takes_time_in_proportion(self):
        start = time.process_time()
        for one in ("@", ":", "/", "a.", "a-", "-", ".", ".git", "/-", "/-/", "a/", "?", "a@", "a:"):
            for before in ("", "https://", "https://github.com/", "https://gitlab.com/a/b/-/tree/", "git@github.com:"):
                try:
                    understand((before + one * 2000)[:2000])
                except Refused:
                    pass
        self.assertLess(time.process_time() - start, 1)


class AddressTest(unittest.TestCase):
    def test_both_ways_to_ask_for_it(self):
        for text in ("https://GitHub.com/Alguien/Prueba/tree/main", "git@github.com:Alguien/Prueba.git"):
            with self.subTest(text=text):
                one = understand(text)
                self.assertEqual(one.https, "https://github.com/Alguien/Prueba.git")
                self.assertEqual(one.ssh, "git@github.com:Alguien/Prueba.git")
                self.assertEqual(one.shown, "github.com/Alguien/Prueba")

    def test_what_comes_out_is_understood_the_same(self):
        for text in GOOD:
            one = understand(text)
            for again in (one.https, one.ssh, one.shown):
                with self.subTest(text=text, again=again):
                    self.assertEqual(understand(again)[:3], one[:3])

    def test_owner(self):
        for text, wanted in (
            ("https://github.com/Alguien/Prueba", "github.com/alguien"), ("git@github.com:ALGUIEN/otra", "github.com/alguien"),
            ("https://www.GitHub.com/Alguien/Prueba", "github.com/alguien"),
            ("https://gitlab.com/Grupo/Sub/b", "gitlab.com/grupo/sub"),
            ("https://bitbucket.org/Equipo/b", "bitbucket.org/equipo"),
            # En otro servidor, «Equipo» y «equipo» pueden ser dos dueños
            ("https://Git.Prueba.example/Equipo/b", "git.prueba.example/Equipo"),
            ("https://github.com.malo.example/Alguien/b", "github.com.malo.example/Alguien"),
        ):
            with self.subTest(text=text):
                self.assertEqual(understand(text).owner_key, wanted)

    def test_fields(self):
        self.assertEqual(understand("https://github.com/a/b/tree/main"),
                         Address(host="github.com", owner="a", name="b", rest="main", is_ssh=False))


class BranchTest(unittest.TestCase):
    def test_the_longest_that_exists(self):
        for rest, branches, wanted in (
            ("feature/x/src", ["feature", "feature/x"], ("feature/x", "src")),
            ("feature/x/src", ["feature/x", "feature"], ("feature/x", "src")), ("main", ["main"], ("main", "")),
            ("main/a/b", ["main"], ("main", "a/b")), ("main/a", ["main", "main/a"], ("main/a", "")),
            ("main/a", ["", "main/", "mai", "main/a/b", "main"], ("main", "a")), ("main", iter(["otra", "main"]), ("main", "")),
        ):
            with self.subTest(rest=rest, wanted=wanted):
                self.assertEqual(pick_branch(rest, branches), wanted)

    def test_none_exists(self):
        for rest, branches in (("main", []), ("main", ["mai", "main2", "Main", "main/x"]), ("clave/x", ["x"]), ("main", [""])):
            with self.subTest(rest=rest, branches=branches):
                with self.assertRaises(Refused) as caught:
                    pick_branch(rest, branches)
                self.assertIn("no está en el repositorio", str(caught.exception))
                self.assertNotIn("clave", str(caught.exception))

    def test_a_branch_that_would_be_an_option_or_another_folder(self):
        """Aunque el servidor diga que existe."""
        for rest in ("", "--upload-pack=id", "-x/a", "main/../..", "main/-x", "/etc", "main\n", "main..x", "main@{1}"):
            with self.subTest(rest=rest), self.assertRaises(Refused):
                pick_branch(rest, [rest, "main", ""])


if __name__ == "__main__":
    unittest.main()
