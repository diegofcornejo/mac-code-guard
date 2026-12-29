"""Clonar lo analizado, con git simulado: nunca se ejecuta git de verdad ni se toca la red."""
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CLONE = REPO / "src/repos/clone_repo.py"
HISTORY = REPO / "src/repos/repo_history.py"

FAKE = r'''#!/usr/bin/python3
import json, os, sys
here = os.path.dirname(os.path.abspath(sys.argv[0]))
args = sys.argv[1:]
with open(os.path.join(here, "log"), "a") as stream:
    stream.write(json.dumps(args) + "\n")
mode_path = os.path.join(here, "mode")
mode = open(mode_path).read().strip() if os.path.exists(mode_path) else ""
cwd = os.getcwd()
index = 0
while index < len(args):
    if args[index] == "-c":
        index += 2
    elif args[index] == "-C":
        cwd = args[index + 1]
        index += 2
    else:
        break
rest = args[index:]
if rest and rest[0] == "clone":
    target = rest[-1]
    os.makedirs(target, exist_ok=True)
    open(os.path.join(target, ".fake"), "w").write("x")
    sys.exit(0)
if rest and rest[0] == "checkout":
    if mode == "fail-checkout":
        sys.exit(1)
    open(os.path.join(cwd, ".head"), "w").write(rest[-1])
    sys.exit(0)
if rest and rest[0] == "rev-parse":
    if rest[1] == "HEAD":
        print(open(os.path.join(cwd, ".head")).read())
        sys.exit(0)
    if "--verify" in rest:
        if mode == "advanced":
            print("b" * 40)
        else:
            print(open(os.path.join(cwd, ".head")).read())
        sys.exit(0)
sys.exit(0)
'''

SHA = "a" * 40


class Clone(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.path = Path(self.root.name)
        self.bin = self.path / "bin"
        self.bin.mkdir()
        git = self.bin / "git"
        git.write_text(FAKE)
        git.chmod(git.stat().st_mode | stat.S_IXUSR)
        self.parent = self.path / "clones"
        self.parent.mkdir()
        self.log = self.bin / "log"
        self.env = dict(os.environ, PATH=str(self.bin) + ":" + os.environ.get("PATH", "/usr/bin:/bin"),
                        HOME=str(self.path / "home"))
        (self.path / "home").mkdir()

    def tearDown(self):
        self.root.cleanup()

    def run_clone(self, *args, **extra):
        env = dict(self.env, **extra)
        done = __import__("subprocess").run(
            [sys.executable, "-I", "-B", str(CLONE), *args], env=env, capture_output=True, text=True)
        return done.returncode, json.loads(done.stdout), env

    def calls(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def test_clone_pins_the_analyzed_commit_without_hooks_or_submodules(self):
        code, result, _ = self.run_clone("https://github.com/alguien/prueba-tecnica.git", "main", SHA, str(self.parent))
        self.assertEqual(code, 0)
        self.assertTrue(result["ok"])
        self.assertFalse(result["advanced"])
        self.assertEqual(result["folder"], str(self.parent / "prueba-tecnica"))
        calls = self.calls()
        clone = next(one for one in calls if "clone" in one)
        self.assertIn("--no-checkout", clone)
        self.assertIn("--no-recurse-submodules", clone)
        self.assertIn("--no-tags", clone)
        self.assertIn("core.hooksPath=/dev/null", clone)
        self.assertIn("filter.lfs.required=false", clone)
        checkout = next(one for one in calls if "checkout" in one)
        self.assertEqual(checkout[-3:], ["-B", "main", SHA])
        self.assertTrue((self.parent / "prueba-tecnica" / ".head").exists())

    def test_advanced_branch_is_reported(self):
        (self.bin / "mode").write_text("advanced")
        code, result, _ = self.run_clone("https://github.com/alguien/prueba-tecnica", "main", SHA, str(self.parent))
        self.assertEqual(code, 0)
        self.assertTrue(result["ok"])
        self.assertTrue(result["advanced"])
        self.assertIn("git pull", result["message"])

    def test_bad_inputs_do_not_run_git(self):
        for args in (
            ("-x", "main", SHA, str(self.parent)),
            ("https://github.com/a/b", "-x", SHA, str(self.parent)),
            ("https://github.com/a/b", "main", "no", str(self.parent)),
            ("https://github.com/a/b", "main", SHA, str(self.path / "no-existe")),
            ("https://github.com/a/b", "mal..rama", SHA, str(self.parent)),
        ):
            with self.subTest(args=args):
                code, result, _ = self.run_clone(*args)
                self.assertEqual(code, 1)
                self.assertFalse(result["ok"])
        (self.parent / "b").mkdir()
        code, result, _ = self.run_clone("https://github.com/a/b", "main", SHA, str(self.parent))
        self.assertEqual((code, result["ok"]), (1, False))
        self.assertIn("Ya existe", result["message"])
        self.assertEqual(self.calls(), [])

    def test_missing_commit_removes_the_copy(self):
        (self.bin / "mode").write_text("fail-checkout")
        code, result, _ = self.run_clone("https://github.com/a/b", "main", SHA, str(self.parent))
        self.assertEqual(code, 1)
        self.assertFalse(result["ok"])
        self.assertIn("analízalo", result["message"].lower())
        self.assertFalse((self.parent / "b").exists())


class History(unittest.TestCase):
    def test_remove_one_report(self):
        import subprocess
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder) / "home"
            data = home / "Library/Application Support/MacCodeGuard"
            data.mkdir(parents=True)
            (data / "repositories.json").write_text(json.dumps(
                {"v": 1, "reports": [{"v": 1, "id": "r1"}, {"v": 1, "id": "r2"}]}))
            env = dict(os.environ, HOME=str(home))
            done = subprocess.run([sys.executable, "-I", "-B", str(HISTORY), "remove", "r1"],
                                  env=env, capture_output=True, text=True)
            self.assertEqual(done.returncode, 0)
            self.assertEqual(json.loads(done.stdout)["removed"], 1)
            saved = json.loads((data / "repositories.json").read_text())
            self.assertEqual([one["id"] for one in saved["reports"]], ["r2"])
            done = subprocess.run([sys.executable, "-I", "-B", str(HISTORY), "remove", "no-existe"],
                                  env=env, capture_output=True, text=True)
            self.assertEqual(json.loads(done.stdout)["removed"], 0)


if __name__ == "__main__":
    unittest.main()
