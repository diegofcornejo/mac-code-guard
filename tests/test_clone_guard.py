"""La pregunta antes de clonar: qué comandos reconoce, dueños de confianza y preferencias guardadas."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "src/repos/clone_guard.py"


class Guard(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.home = Path(self.root.name) / "home"
        self.data = self.home / "Library/Application Support/MacCodeGuard"
        self.data.mkdir(parents=True)
        self.env = dict(os.environ, HOME=str(self.home))

    def tearDown(self):
        self.root.cleanup()

    def run_script(self, *args):
        done = subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), *args],
                              env=self.env, capture_output=True, text=True)
        return done.returncode, done.stdout.splitlines()

    def test_off_and_pass_commands(self):
        self.assertEqual(self.run_script("decide", "git", "status")[1], ["pass"])
        self.assertEqual(self.run_script("decide", "git", "clone", "https://github.com/a/b")[1], ["off"])
        code, lines = self.run_script("enable")
        self.assertEqual(code, 0)
        self.assertEqual(self.run_script("decide", "git", "status")[1], ["pass"])
        self.assertEqual(self.run_script("decide", "git", "clone", "./local")[1], ["pass"])
        self.assertEqual(self.run_script("decide", "git", "clone", "git@github.com:a/b.git")[0], 0)
        self.assertEqual(self.run_script("decide", "git", "clone", "git@github.com:a/b.git")[1][0], "prompt")

    def test_decide_git_and_gh(self):
        self.run_script("enable")
        code, lines = self.run_script("decide", "git", "-C", "/x", "clone", "--depth", "1", "-b", "main",
                                      "https://user:secret@github.com/Alguien/Prueba.git", "dest")
        self.assertEqual(lines, ["prompt", "https://github.com/Alguien/Prueba.git", "github.com", "Alguien",
                                 "git", "dest"])
        code, lines = self.run_script("decide", "gh", "repo", "clone", "alguien/prueba", "carpeta")
        self.assertEqual(lines, ["prompt", "https://github.com/alguien/prueba", "github.com", "alguien",
                                 "gh", "carpeta"])
        self.assertEqual(self.run_script("decide", "gh", "pr", "list")[1], ["pass"])
        self.assertEqual(self.run_script("decide", "git", "clone", "https://gitlab.com/otro/repo")[1][2:4],
                         ["gitlab.com", "otro"])

    def test_trust_and_disable(self):
        self.run_script("enable")
        self.assertEqual(self.run_script("decide", "git", "clone", "https://github.com/Alguien/Prueba")[1][0], "prompt")
        code, out = self.run_script("trust", "GitHub.com", "Alguien")
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out[0])["ok"])
        self.assertEqual(self.run_script("decide", "git", "clone", "https://github.com/alguien/otra")[1], ["pass"])
        self.assertEqual(self.run_script("decide", "git", "clone", "https://github.com/otro/otra")[1][0], "prompt")
        self.assertEqual(self.run_script("trust", "github.com", "malo/x")[1], [json.dumps({"ok": False})])
        self.assertEqual(self.run_script("untrust", "github.com", "alguien")[0], 0)
        self.assertEqual(self.run_script("decide", "git", "clone", "https://github.com/alguien/otra")[1][0], "prompt")
        self.run_script("disable")
        self.assertEqual(self.run_script("decide", "git", "clone", "https://github.com/otro/otra")[1], ["off"])

    def test_install_preference_and_last_report(self):
        self.assertEqual(self.run_script("get-install")[1], [""])
        self.run_script("set-install", "n")
        self.assertEqual(self.run_script("get-install")[1], ["n"])
        report = {"v": 1, "id": "r1", "checked": "2026-12-28T10:00:00-03:00", "address": "https://github.com/a/b.git",
                  "branch": "main", "commit": "a" * 40, "conclusion": "no", "findings": [], "phases": {},
                  "missing": [], "unchecked": [], "installed": False, "coverage": [0, 0], "candidates": [], "text": ""}
        (self.data / "repositories.json").write_text(json.dumps({"v": 1, "reports": [report]}))
        code, lines = self.run_script("last-report")
        self.assertEqual(code, 0)
        self.assertEqual(lines, ["no", "https://github.com/a/b.git", "main", "a" * 40])


if __name__ == "__main__":
    unittest.main()
