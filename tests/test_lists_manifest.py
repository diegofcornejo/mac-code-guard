"""Pruebas de tools/lists-manifest.py, del manifiesto que está en el repositorio y del Action diario de las listas.

Sin red. Las fechas de git se prueban en un repositorio de verdad, inventado en una carpeta temporal.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src/lib"))

import lists_store  # noqa: E402
from lists_store import LISTS  # noqa: E402

TOOL = ROOT / "tools/lists-manifest.py"
DATA = ROOT / "src/repos/data"
WORKFLOW = ROOT / ".github/workflows/lists.yml"
TODAY = "2026-12-29"
GIT_ENV = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_PAGER": "cat", "LC_ALL": "C"}


def git_env(**more):
    return {**os.environ, **GIT_ENV, **more}


class ManifestToolTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "src/repos").mkdir(parents=True)
        shutil.copytree(DATA, self.root / "src/repos/data")
        (self.root / "src/repos/data/lists.json").unlink(missing_ok=True)

    @property
    def data(self):
        return self.root / "src/repos/data"

    def run_tool(self, *arguments):
        return subprocess.run([sys.executable, "-I", "-B", str(TOOL), *arguments], capture_output=True, text=True,
                              timeout=120, env=git_env())

    def saved(self):
        return json.loads((self.data / "lists.json").read_text("utf-8"))

    def git(self, *arguments, **dates):
        done = subprocess.run(["git", "-C", str(self.root), "-c", "user.name=Prueba", "-c", "user.email=prueba@example.invalid",
                               "-c", "commit.gpgsign=false", *arguments], capture_output=True, text=True, timeout=120,
                              env=git_env(**dates))
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def test_without_git_the_manifest_takes_the_date_it_is_given(self):
        done = self.run_tool("--root", str(self.root), "--today", TODAY)
        self.assertEqual(done.returncode, 0, done.stderr)
        result = self.saved()
        self.assertEqual(list(result), ["version", "lists"])
        self.assertEqual(result["version"], 1)
        self.assertEqual(list(result["lists"]), list(LISTS))
        wanted = lists_store.manifest(str(self.data), dict.fromkeys(LISTS, TODAY))
        self.assertEqual(result, wanted)
        for name in LISTS:
            self.assertEqual(list(result["lists"][name]), ["sha256", "count", "date", "version"])
            self.assertEqual(result["lists"][name]["date"], TODAY)
        for name in ("known.txt", "pass_through.txt"):
            self.assertIsNone(result["lists"][name]["version"])
        for name in ("suffixes.txt", "shared_hosting.txt", "rdap.txt"):
            self.assertIsInstance(result["lists"][name]["version"], str)
        before = (self.data / "lists.json").read_bytes()
        again = self.run_tool("--root", str(self.root), "--today", TODAY)
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual((self.data / "lists.json").read_bytes(), before)

    def test_with_git_each_date_is_the_last_commit_of_its_list(self):
        self.git("init", "-q")
        self.git("add", "src/repos/data/known.txt")
        self.git("commit", "-q", "-m", "known", GIT_AUTHOR_DATE="2026-12-20T12:00:00+00:00",
                 GIT_COMMITTER_DATE="2026-12-20T12:00:00+00:00")
        self.git("add", "src/repos/data/pass_through.txt")
        self.git("commit", "-q", "-m", "pass_through", GIT_AUTHOR_DATE="2026-12-21T12:00:00+00:00",
                 GIT_COMMITTER_DATE="2026-12-21T12:00:00+00:00")
        done = self.run_tool("--root", str(self.root), "--today", TODAY)
        self.assertEqual(done.returncode, 0, done.stderr)
        dates = {name: entry["date"] for name, entry in self.saved()["lists"].items()}
        self.assertEqual(dates["known.txt"], "2026-12-20")
        self.assertEqual(dates["pass_through.txt"], "2026-12-21")
        for name in ("suffixes.txt", "shared_hosting.txt", "rdap.txt"):  # sin commit: la fecha de hoy
            self.assertEqual(dates[name], TODAY)
        wanted = lists_store.manifest(str(self.data), dates)
        self.assertEqual(self.saved(), wanted)

    def test_a_list_changed_after_its_commit_takes_the_date_of_today(self):
        self.git("init", "-q")
        empty = self.run_tool("--root", str(self.root), "--today", "2026-12-01")  # sin ningún commit todavía
        self.assertEqual(empty.returncode, 0, empty.stderr)
        self.assertEqual({entry["date"] for entry in self.saved()["lists"].values()}, {"2026-12-01"})
        self.git("add", "src/repos/data/known.txt", "src/repos/data/pass_through.txt")
        self.git("commit", "-q", "-m", "listas", GIT_AUTHOR_DATE="2026-12-20T12:00:00+00:00",
                 GIT_COMMITTER_DATE="2026-12-20T12:00:00+00:00")
        old = (self.data / "known.txt").read_bytes()
        (self.data / "known.txt").write_bytes(old + b"sitio-nuevo.com\n")
        done = self.run_tool("--root", str(self.root), "--today", TODAY)
        self.assertEqual(done.returncode, 0, done.stderr)
        dates = {name: entry["date"] for name, entry in self.saved()["lists"].items()}
        self.assertEqual(dates["known.txt"], TODAY)  # cambió después de su commit
        self.assertEqual(dates["pass_through.txt"], "2026-12-20")  # sigue como se guardó

        self.git("add", "src/repos/data/known.txt")  # en el índice, todavía sin commit
        staged = self.run_tool("--root", str(self.root), "--today", "2026-12-30")
        self.assertEqual(staged.returncode, 0, staged.stderr)
        self.assertEqual(self.saved()["lists"]["known.txt"]["date"], "2026-12-30")

        self.git("commit", "-q", "-m", "known", GIT_AUTHOR_DATE="2026-12-31T09:00:00+00:00",
                 GIT_COMMITTER_DATE="2026-12-31T09:00:00+00:00")
        committed = self.run_tool("--root", str(self.root), "--today", "2027-01-02")
        self.assertEqual(committed.returncode, 0, committed.stderr)
        self.assertEqual(self.saved()["lists"]["known.txt"]["date"], "2026-12-31")  # la de su contenido

    def test_the_manifest_of_the_pushed_commit_agrees_with_git_the_next_day(self):
        """Un día de trabajo del Action: cambia una lista que ya tenía commit, escribe el manifiesto y hace el commit. Al
        día siguiente, sin cambios en las listas, el manifiesto queda igual y su fecha es la que dice git del commit."""
        self.git("init", "-q")
        self.git("add", *(f"src/repos/data/{name}" for name in LISTS))
        self.git("commit", "-q", "-m", "listas", GIT_AUTHOR_DATE="2026-12-20T12:00:00+00:00",
                 GIT_COMMITTER_DATE="2026-12-20T12:00:00+00:00")
        new = b"# Terminaciones, versi\xc3\xb3n 2027-01-01_00-00-00_UTC.\ncom\nuk\n"
        (self.data / "suffixes.txt").write_bytes(new)
        first = self.run_tool("--root", str(self.root), "--today", "2026-12-30")
        self.assertEqual(first.returncode, 0, first.stderr)
        pushed = (self.data / "lists.json").read_bytes()
        self.assertEqual(json.loads(pushed)["lists"]["suffixes.txt"]["date"], "2026-12-30")
        self.git("add", "src/repos/data/suffixes.txt", "src/repos/data/shared_hosting.txt", "src/repos/data/rdap.txt",
                 "src/repos/data/lists.json")
        self.git("commit", "-q", "-m", "listas", GIT_AUTHOR_DATE="2026-12-30T05:18:00+00:00",
                 GIT_COMMITTER_DATE="2026-12-30T05:18:00+00:00")
        next_day = self.run_tool("--root", str(self.root), "--today", "2026-12-31")
        self.assertEqual(next_day.returncode, 0, next_day.stderr)
        self.assertEqual((self.data / "lists.json").read_bytes(), pushed)
        dates = {name: entry["date"] for name, entry in json.loads(pushed)["lists"].items()}
        self.assertEqual(dates["suffixes.txt"], "2026-12-30")
        self.assertEqual(dates["known.txt"], "2026-12-20")
        for name in LISTS:
            done = subprocess.run(
                ["git", "-C", str(self.root), "-c", "log.showSignature=false", "log", "-1", "--format=%cs", "--",
                 f"src/repos/data/{name}"], capture_output=True, text=True, timeout=60, env=git_env())
            with self.subTest(name=name):
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(dates[name], done.stdout.strip())

    def test_also_takes_the_options_with_an_equal_sign(self):
        done = self.run_tool(f"--root={self.root}", f"--today={TODAY}")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.saved(), lists_store.manifest(str(self.data), dict.fromkeys(LISTS, TODAY)))

    def test_refuses_what_it_does_not_understand(self):
        for arguments in (("--otra",), ("--root",), ("--today",), ("--root=",), ("--today=",), ("--today", "ayer"),
                          ("--today", "2026-13-01"), ("--root", str(self.root), "sobra")):
            with self.subTest(arguments=arguments):
                done = self.run_tool(*arguments)
                self.assertEqual(done.returncode, 2, done.stderr)
                self.assertIn("Uso:", done.stderr)
        self.assertFalse((self.data / "lists.json").exists())
        done = self.run_tool("--root", str(self.root / "no-existe"), "--today", TODAY)
        self.assertEqual(done.returncode, 1)
        self.assertIn("lists.json", done.stderr)


class RepositoryManifestTest(unittest.TestCase):
    def test_the_manifest_in_the_repository_matches_the_five_lists(self):
        path = DATA / "lists.json"
        self.assertTrue(path.is_file(), "falta src/repos/data/lists.json")
        saved = json.loads(path.read_text("utf-8"))
        self.assertIsNone(lists_store.manifest_errors(saved))
        self.assertEqual(saved["version"], 1)
        self.assertEqual(list(saved["lists"]), list(LISTS))
        dates = {name: saved["lists"][name]["date"] for name in LISTS}
        self.assertEqual(saved, lists_store.manifest(str(DATA), dates))

    def test_the_manifest_is_written_the_same_way_the_tool_writes_it(self):
        saved = (DATA / "lists.json").read_text("utf-8")
        self.assertEqual(saved, json.dumps(json.loads(saved), ensure_ascii=False, indent=2) + "\n")

    def test_the_dates_are_the_last_commit_of_each_list_when_there_is_git(self):
        if not (ROOT / ".git").exists():
            self.skipTest("la copia de tests/all.zsh no trae git")
        saved = json.loads((DATA / "lists.json").read_text("utf-8"))
        for name in LISTS:
            done = subprocess.run(
                ["git", "-C", str(ROOT), "-c", "log.showSignature=false", "log", "-1", "--format=%cs", "--",
                 f"src/repos/data/{name}"], capture_output=True, text=True, timeout=60, env=git_env())
            with self.subTest(name=name):
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(saved["lists"][name]["date"], done.stdout.strip())


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        self.text = WORKFLOW.read_text("utf-8")

    def test_it_runs_every_day_and_also_by_hand(self):
        self.assertRegex(self.text, r"(?m)^\s*schedule:")
        self.assertIn('cron: "17 5 * * *"', self.text)
        self.assertIn("workflow_dispatch", self.text)
        self.assertRegex(self.text, r"(?m)^\s*-\s*cron:")

    def test_the_runner_has_the_python_of_the_mac(self):
        """Python 3.9 es el de Apple. GitHub no lo tiene desde Ubuntu 26.04, y `ubuntu-latest` cambia sin avisar aquí."""
        self.assertIn('python-version: "3.9"', self.text)
        self.assertRegex(self.text, r"(?m)^    runs-on: ubuntu-24\.04(?:\s|$)")

    def test_it_runs_both_programs_and_shows_the_new_domains_of_osv(self):
        for part in ("python3 -I -B tools/update-domains.py", "python3 -I -B tools/lists-manifest.py",
                     "python3 -I -B tools/update-domains.py --osv", "tools/osv-left-out.txt"):
            self.assertIn(part, self.text)

    def test_it_commits_only_the_generated_lists_and_their_manifest(self):
        added = [line.split() for line in self.text.splitlines() if line.strip().startswith("git add")]
        self.assertEqual(added, [["git", "add", "src/repos/data/suffixes.txt", "src/repos/data/shared_hosting.txt",
                                  "src/repos/data/rdap.txt", "src/repos/data/lists.json"]])
        for name in ("known.txt", "pass_through.txt"):
            self.assertNotIn(name, self.text)
        self.assertNotRegex(self.text, r"git (?:add (?:-A|--all|\.)|commit -a)")
        self.assertIn("fetch-depth: 0", self.text)

    def test_it_has_what_it_needs_to_commit_and_to_open_an_issue(self):
        for part in ("setup-python", "contents: write", "issues: write", "secrets.GITHUB_TOKEN", "gh issue"):
            self.assertIn(part, self.text)


class IssueTest(unittest.TestCase):
    """El issue de los dominios de OSV. Corre el paso del Action como está escrito, con la búsqueda y gh simulados."""
    FOUND = ("suffixes.txt: sin cambios\nOSV: 9 reportes, y 2 dominios sin revisar\n"
             "  malo-uno[.]com, en 2 (MAL-2027-13)\n  malo-dos[.]co[.]uk, en 1 (MAL-2027-16)\n"
             "1 reportes no se pudieron leer\n")
    NOTHING = "suffixes.txt: sin cambios\nOSV: 9 reportes, y 0 dominios sin revisar\n"
    TITLE = "Unreviewed OSV domains"

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        step = WORKFLOW.read_text("utf-8").split("      - name: Mostrar los dominios de OSV sin revisar\n")[1]
        self.step = textwrap.dedent(step.split("        run: |\n")[1])
        self.program("python3", f"""case "$*" in
  *tools/update-domains.py*) cat "$HERE/found.txt" ;;
  *) exec '{sys.executable}' "$@" ;;
esac""")
        self.program("gh", """if [ "$2" = list ]; then cat "$HERE/open.json"; exit; fi
printf '%s\\n' "$@" > "$HERE/asked.txt"
while [ $# -gt 0 ]; do [ "$1" != --body-file ] || cat "$2" > "$HERE/body.md"; shift; done""")

    def program(self, name, text):
        file = self.folder / "bin" / name
        file.parent.mkdir(exist_ok=True)
        file.write_text(f"#!/bin/bash\n{text}\n", "utf-8")
        file.chmod(0o755)

    def run_step(self, found, *issues):
        """Lo que se le pidió a gh, y el texto del issue."""
        (self.folder / "found.txt").write_text(found, "utf-8")
        (self.folder / "open.json").write_text(json.dumps([{"number": n, "title": title} for n, title in issues]), "utf-8")
        done = subprocess.run(
            ["/bin/bash", "-e", "-c", self.step], cwd=self.folder, capture_output=True, text=True, timeout=60,
            env={"PATH": f"{self.folder}/bin:/usr/bin:/bin", "HERE": str(self.folder), "RUNNER_TEMP": str(self.folder),
                 "GITHUB_SERVER_URL": "https://github.com", "GITHUB_REPOSITORY": "x/y", "GITHUB_RUN_ID": "42"})
        self.assertEqual(done.returncode, 0, done.stderr)
        asked, body = self.folder / "asked.txt", self.folder / "body.md"
        return (asked.read_text("utf-8").splitlines() if asked.exists() else None,
                body.read_text("utf-8") if body.exists() else None)

    def test_it_is_written_in_english_with_every_domain(self):
        asked, body = self.run_step(self.FOUND)
        self.assertEqual(asked[:4], ["issue", "create", "--title", self.TITLE])
        self.assertEqual(body, (
            "These domains appear in OSV npm malware reports and have not been reviewed. Review each one and add it to the "
            "repository's list of known domains or to `tools/osv-left-out.txt`. Do not visit them.\n\n"
            "- malo-uno[.]com, in 2 reports (MAL-2027-13)\n- malo-dos[.]co[.]uk, in 1 report (MAL-2027-16)\n\n"
            "[Full output of the search](https://github.com/x/y/actions/runs/42)\n"))

    def test_the_open_one_is_updated_instead_of_opening_another(self):
        asked, _ = self.run_step(self.FOUND, (3, "Otra cosa"), (7, self.TITLE))
        self.assertEqual(asked[:5], ["issue", "edit", "7", "--title", self.TITLE])

    def test_it_is_closed_in_english_when_there_is_nothing_left(self):
        asked, body = self.run_step(self.NOTHING, (7, self.TITLE))
        self.assertEqual((asked, body), (
            ["issue", "close", "7", "--comment", "There are no unreviewed OSV domains left."], None))

    def test_without_new_domains_or_an_open_one_nothing_is_asked(self):
        self.assertEqual(self.run_step(self.NOTHING), (None, None))


if __name__ == "__main__":
    unittest.main()
