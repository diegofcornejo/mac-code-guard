"""La actualización desde la ventana: validar el clon, traer la etiqueta publicada, compilar y terminar.

Se simulan git y los scripts; lo que se comprueba es el orden, las comprobaciones y las respuestas JSON.
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "repos"))

import update_install  # noqa: E402


class UpdateInstallCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name)
        self.home = self.top / "home"
        self.data = self.home / "Library/Application Support/MacCodeGuard"
        self.data.mkdir(parents=True)
        self.clone = self.home / "mac-code-guard"
        (self.clone / "install").mkdir(parents=True)
        (self.clone / "VERSION").write_text("1.2.0\n")
        for name in ("check-prereqs.zsh", "build.zsh", "verify.zsh"):
            (self.clone / "install" / name).write_text("")
        self.stage = self.home / "Library/Caches/mac-code-guard-build/stage"
        (self.stage / "install").mkdir(parents=True)
        (self.stage / "install/install-root.zsh").write_text("")
        (self.data / "config.json").write_text(json.dumps({"clone": str(self.clone)}))
        self.patch = mock.patch.dict(os.environ, {"HOME": str(self.home), "USER": "ana", "TMPDIR": str(self.top)})
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def call(self, function, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = function(*args)
        return code, json.loads(out.getvalue())

    def git(self, overrides=None):
        calls = []
        answers = {
            ("remote", "get-url", "origin"): (0, "https://github.com/diegofcornejo/mac-code-guard.git\n"),
            ("status", "--porcelain", "--untracked-files=all"): (0, ""),
            ("fetch", "--quiet", "--tags", "origin"): (0, ""),
            ("rev-parse", "--verify", "v1.2.0^{commit}"): (0, "a" * 40 + "\n"),
            ("checkout", "--quiet", "--detach", "v1.2.0"): (0, ""),
        }
        answers.update(overrides or {})

        def fake(clone, *args, timeout=180):
            calls.append((clone, args))
            return answers[args]

        return fake, calls

    def test_prepare_pulls_the_release_tag_and_builds(self):
        git, git_calls = self.git()
        calls = []

        def run(words, timeout, cwd=None):
            calls.append(words)
            return 0, ""

        with mock.patch.object(update_install, "_git", git), mock.patch.object(update_install, "_run", run):
            code, answer = self.call(update_install.prepare, "1.2.0")
        self.assertEqual((code, answer["ok"], answer["stage"]), (0, True, str(self.stage)))
        self.assertIn((str(self.clone), ("fetch", "--quiet", "--tags", "origin")), git_calls)
        self.assertIn((str(self.clone), ("checkout", "--quiet", "--detach", "v1.2.0")), git_calls)
        self.assertTrue(any("build.zsh" in one[2] for one in calls))

    def test_prepare_refuses_a_dirty_clone_or_wrong_origin(self):
        cases = [
            ({("remote", "get-url", "origin"): (0, "https://github.com/otro/repo.git\n")}, "repositorio oficial"),
            ({("status", "--porcelain", "--untracked-files=all"): (0, " M VERSION\n")}, "cambios locales"),
            ({("rev-parse", "--verify", "v1.2.0^{commit}"): (1, "")}, "No se encontró la etiqueta v1.2.0"),
            ({("checkout", "--quiet", "--detach", "v1.2.0"): (1, "error: no se pudo")}, "No se pudo poner el clon"),
        ]
        for overrides, expected in cases:
            with self.subTest(expected=expected):
                git, _ = self.git(overrides)
                with mock.patch.object(update_install, "_git", git), \
                        mock.patch.object(update_install, "_run", return_value=(0, "")):
                    code, answer = self.call(update_install.prepare, "1.2.0")
                self.assertEqual(code, 1)
                self.assertFalse(answer["ok"])
                self.assertIn(expected, answer["message"])

    def test_prepare_refuses_wrong_version_in_the_clone(self):
        (self.clone / "VERSION").write_text("1.1.0\n")
        with mock.patch.object(update_install, "_git", self.git()[0]), \
                mock.patch.object(update_install, "_run", return_value=(0, "")):
            code, answer = self.call(update_install.prepare, "1.2.0")
        self.assertEqual(code, 1)
        self.assertIn("VERSION del clon", answer["message"])

    def test_prepare_refuses_a_failed_build(self):
        git, _ = self.git()

        def run(words, timeout, cwd=None):
            return 1, "algo salió mal"

        with mock.patch.object(update_install, "_git", git), mock.patch.object(update_install, "_run", run):
            code, answer = self.call(update_install.prepare, "1.2.0")
        self.assertEqual(code, 1)
        self.assertIn("No se pudo compilar", answer["message"])

    def test_prepare_rejects_bad_versions_and_missing_clone(self):
        for version in ("1.2", "v1.2.0", "1.2.0-beta", "1.2.0\n1.3.0", ""):
            with self.subTest(version=version):
                code, answer = self.call(update_install.prepare, version)
                self.assertEqual(code, 1)
                self.assertIn("versión", answer["message"])
        (self.data / "config.json").write_text('{"clone": 3}')
        code, answer = self.call(update_install.prepare, "1.2.0")
        self.assertEqual(code, 1)
        self.assertIn("dónde está el clon", answer["message"])

    def installed(self, version="1.2.0"):
        root = self.top / "root"
        (root / "install").mkdir(parents=True)
        (root / "VERSION").write_text(version + "\n")
        for name in ("setup-user.zsh", "start.zsh"):
            (root / "install" / name).write_text("")
        (root / "mac-code-guard.zsh").write_text("")
        (root / "restart-bar.zsh").write_text("")
        return root

    def test_finish_runs_the_three_user_steps_and_verifies(self):
        root = self.installed()
        calls = []

        def run(words, timeout, cwd=None):
            calls.append(words)
            return 0, "Listo: todo bien."

        popen = []
        with mock.patch.object(update_install, "ROOT", root), \
                mock.patch.object(update_install, "INSTALL", root / "install"), \
                mock.patch.object(update_install, "_run", run), \
                mock.patch.object(update_install.subprocess, "Popen", lambda words, **kw: popen.append((words, kw))):
            code, answer = self.call(update_install.finish, "1.2.0")
        self.assertEqual((code, answer["ok"]), (0, True))
        self.assertEqual([Path(one[2]).name for one in calls], [
            "setup-user.zsh", "start.zsh", "mac-code-guard.zsh", "verify.zsh",
        ])
        self.assertIn("--no-bar", calls[1])
        self.assertIn("--finish-install", calls[2])
        self.assertEqual(calls[0][-2:], ["--clone", str(self.clone)])
        # El reinicio lo hace quien instala, no la app vieja: sobre la 1.5.x su kickstart fallaba y quedaba el proceso
        # anterior. Se lanza desacoplado y con 2 s de espera para que la app vieja termine primero.
        self.assertEqual(len(popen), 1)
        words, options = popen[0]
        self.assertEqual(words[:3], ["/bin/sh", "-c", 'sleep 2; exec /bin/zsh -f "$1"'])
        self.assertEqual(words[-1], str(root / "restart-bar.zsh"))
        self.assertTrue(options["start_new_session"])
        self.assertEqual(options["stderr"], update_install.subprocess.DEVNULL)

    def test_finish_verifies_knowing_the_bar_will_restart(self):
        root = self.installed()
        calls = []

        def run(words, timeout, cwd=None):
            calls.append(words)
            # Como verify.zsh de verdad: con el ícono viejo, falla si no se le dice que se va a reiniciar.
            if Path(words[2]).name == "verify.zsh" and "--bar-will-restart" not in words:
                return 1, "Mal: el ícono todavía corre la versión de antes de la última instalación."
            return 0, ""

        popen = []
        with mock.patch.object(update_install, "ROOT", root), \
                mock.patch.object(update_install, "INSTALL", root / "install"), \
                mock.patch.object(update_install, "_run", run), \
                mock.patch.object(update_install.subprocess, "Popen", lambda words, **kw: popen.append((words, kw))):
            code, answer = self.call(update_install.finish, "1.2.0")
        self.assertEqual((code, answer["ok"]), (0, True))
        self.assertEqual(Path(calls[-1][2]).name, "verify.zsh")
        self.assertIn("--bar-will-restart", calls[-1])
        self.assertEqual(len(popen), 1, "falla en verify no debe impedir el reinicio")

    def test_finish_fails_if_the_restart_cannot_be_spawned(self):
        root = self.installed()
        with mock.patch.object(update_install, "ROOT", root), \
                mock.patch.object(update_install, "INSTALL", root / "install"), \
                mock.patch.object(update_install, "_run", return_value=(0, "")), \
                mock.patch.object(update_install.subprocess, "Popen", side_effect=OSError("sin permiso")):
            code, answer = self.call(update_install.finish, "1.2.0")
        self.assertEqual(code, 1)
        self.assertIn("no se pudo reiniciar la app", answer["message"])

    def test_finish_fails_if_restart_script_is_missing(self):
        root = self.installed()
        (root / "restart-bar.zsh").unlink()
        with mock.patch.object(update_install, "ROOT", root), \
                mock.patch.object(update_install, "INSTALL", root / "install"), \
                mock.patch.object(update_install, "_run", return_value=(0, "")):
            code, answer = self.call(update_install.finish, "1.2.0")
        self.assertEqual(code, 1)
        self.assertIn("no se pudo reiniciar la app", answer["message"])

    def test_finish_stops_if_the_installed_version_is_not_the_new_one(self):
        root = self.installed("1.1.0")
        with mock.patch.object(update_install, "ROOT", root), \
                mock.patch.object(update_install, "INSTALL", root / "install"):
            code, answer = self.call(update_install.finish, "1.2.0")
        self.assertEqual(code, 1)
        self.assertIn("no quedó en la versión 1.2.0", answer["message"])

    def test_finish_reports_a_failed_step_and_cleans_controls(self):
        root = self.installed()

        def run(words, timeout, cwd=None):
            if len(words) > 2 and words[2].endswith("verify.zsh"):
                return 1, "Mal: \x1b[31mno está la vigilancia\x07"
            return 0, ""

        with mock.patch.object(update_install, "ROOT", root), \
                mock.patch.object(update_install, "INSTALL", root / "install"), \
                mock.patch.object(update_install, "_run", run):
            code, answer = self.call(update_install.finish, "1.2.0")
        self.assertEqual(code, 1)
        self.assertIn("comprobación falló", answer["message"])
        self.assertIn("no está la vigilancia", answer["message"])
        self.assertNotIn("\x1b", answer["message"])
        self.assertNotIn("\x07", answer["message"])

    def test_origin_must_be_the_project(self):
        for url in ("https://github.com/diegofcornejo/mac-code-guard.git",
                    "https://github.com/diegofcornejo/mac-code-guard/",
                    "git@github.com:diegofcornejo/mac-code-guard.git"):
            with self.subTest(url=url):
                self.assertTrue(update_install._origin_ok(url))
        for url in ("https://github.com/otro/repo.git", "", "file:///tmp/x"):
            with self.subTest(url=url):
                self.assertFalse(update_install._origin_ok(url))


if __name__ == "__main__":
    unittest.main()
