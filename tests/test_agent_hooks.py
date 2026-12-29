"""Los avisos previos de los agentes: configuración ajena intacta, copia antes de cambiar y respuestas por agente."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src/repos"))

import agent_hooks  # noqa: E402

SCRIPT = REPO / "src/repos/clone_guard.py"


class Hooks(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.home = Path(self.root.name) / "home"
        self.home.mkdir()
        self.data = self.home / "Library/Application Support/MacCodeGuard"
        self.data.mkdir(parents=True)
        self.env = dict(os.environ, HOME=str(self.home))
        self.patch = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.root.cleanup()

    def script(self, *args, stdin=""):
        return subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), *args], env=self.env,
                              input=stdin, capture_output=True, text=True)

    def write(self, relative, value):
        path = self.home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value if isinstance(value, str) else json.dumps(value))
        return path

    def test_claude_adds_and_removes_only_ours(self):
        settings = self.write(".claude/settings.json", {"theme": "dark", "hooks": {"PreToolUse": [
            {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo otro"}]}]}})
        self.assertTrue(agent_hooks.set_agent("claude", True)[0])
        value = json.loads(settings.read_text())
        self.assertEqual(value["theme"], "dark")
        rows = value["hooks"]["PreToolUse"]
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["hooks"][0]["command"], "echo otro")
        self.assertIn("agent-check claude", rows[1]["hooks"][0]["command"])
        backups = list((self.data / "respaldos").glob("settings.json.*.bak"))
        self.assertEqual(len(backups), 1)
        self.assertTrue(agent_hooks.enabled("claude"))
        self.assertTrue(agent_hooks.set_agent("claude", False)[0])
        value = json.loads(settings.read_text())
        self.assertEqual(value["hooks"]["PreToolUse"], [
            {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo otro"}]}])
        self.assertFalse(agent_hooks.enabled("claude"))

    def test_invalid_json_is_not_written(self):
        settings = self.write(".claude/settings.json", '{"roto":')
        before = settings.read_bytes()
        ok, message = agent_hooks.set_agent("claude", True)
        self.assertFalse(ok)
        self.assertIn("No se entiende", message)
        self.assertEqual(settings.read_bytes(), before)

    def test_codex_needs_approval_until_it_runs(self):
        self.write(".codex/hooks.json", {"project_doc_max_bytes": 1024})
        self.assertTrue(agent_hooks.set_agent("codex", True)[0])
        rows = {one["id"]: one for one in agent_hooks.status()}
        self.assertTrue(rows["codex"]["enabled"])
        self.assertTrue(rows["codex"]["needsApproval"])
        self.write("Library/Application Support/MacCodeGuard/git-clone-prompt", "on\n")
        done = self.script("agent-check", "codex", stdin=json.dumps({"tool_input": {"command": "ls -la"}}))
        self.assertEqual(done.returncode, 0)
        rows = {one["id"]: one for one in agent_hooks.status()}
        self.assertFalse(rows["codex"]["needsApproval"])

    def test_deny_answers_per_agent(self):
        self.write("Library/Application Support/MacCodeGuard/git-clone-prompt", "on\n")
        command = "git clone https://github.com/alguien/prueba.git carpeta"
        for agent, key in (("claude", "hookSpecificOutput"), ("codex", "hookSpecificOutput"),
                           ("copilot", "permissionDecision"), ("gemini", "decision")):
            with self.subTest(agent=agent):
                done = self.script("agent-check", agent, stdin=json.dumps({"tool_input": {"command": command}}))
                self.assertEqual(done.returncode, 0)
                value = json.loads(done.stdout)
                self.assertIn(key, value)
                self.assertEqual(value.get("permissionDecision") or value.get("decision") or
                                 value["hookSpecificOutput"]["permissionDecision"], "deny")
                self.assertIn("mac-code-guard --analyze-repo", json.dumps(value))
        for agent in ("opencode", "pi"):
            with self.subTest(agent=agent):
                done = self.script("agent-check", agent, stdin=json.dumps({"command": command}))
                self.assertEqual(done.returncode, 2)
                self.assertTrue(json.loads(done.stdout)["block"])
        # Con la opción apagada o un comando sin clon, no dice nada.
        self.write("Library/Application Support/MacCodeGuard/git-clone-prompt", "")
        done = self.script("agent-check", "claude", stdin=json.dumps({"command": command}))
        self.assertEqual((done.returncode, done.stdout), (0, ""))
        self.write("Library/Application Support/MacCodeGuard/git-clone-prompt", "on\n")
        done = self.script("agent-check", "claude", stdin=json.dumps({"command": "npm test"}))
        self.assertEqual((done.returncode, done.stdout), (0, ""))

    def test_plugins_for_opencode_and_pi(self):
        self.write(".config/opencode/.keep", "")
        self.assertTrue(agent_hooks.set_agent("opencode", True)[0])
        plugin = self.home / ".config/opencode/plugins/mac-code-guard.js"
        self.assertIn("clone_guard.py", plugin.read_text())
        self.assertIn("tool.execute.before", plugin.read_text())
        self.assertTrue(agent_hooks.set_agent("opencode", False)[0])
        self.assertFalse(plugin.exists())
        self.write(".pi/.keep", "")
        self.assertTrue(agent_hooks.set_agent("pi", True)[0])
        extension = self.home / ".pi/agent/extensions/mac-code-guard.ts"
        self.assertIn("tool_call", extension.read_text())
        self.assertIn("block: true", extension.read_text())
        self.assertTrue(agent_hooks.set_agent("pi", False)[0])

    def test_gemini_writes_where_it_is_installed(self):
        settings = self.write(".gemini/settings.json", {"theme": "dark"})
        self.assertTrue(agent_hooks.set_agent("gemini", True)[0])
        value = json.loads(settings.read_text())
        self.assertEqual(value["theme"], "dark")
        self.assertIn("BeforeTool", value["hooks"])
        self.assertIn("agent-check gemini", value["hooks"]["BeforeTool"][0]["hooks"][0]["command"])
        self.assertTrue(agent_hooks.set_agent("gemini", False)[0])
        value = json.loads(settings.read_text())
        self.assertEqual(value, {"theme": "dark"})

    def test_remove_all_clears_installed_hooks(self):
        self.write(".claude/settings.json", {"theme": "dark"})
        self.write(".codex/hooks.json", {})
        self.assertTrue(agent_hooks.set_agent("claude", True)[0])
        self.assertTrue(agent_hooks.set_agent("codex", True)[0])
        with mock.patch.dict(os.environ, {"HOME": str(self.home)}):
            self.assertTrue(agent_hooks.remove_all())
        self.assertEqual(json.loads((self.home / ".claude/settings.json").read_text()), {"theme": "dark"})
        self.assertFalse(agent_hooks.enabled("claude"))
        self.assertFalse(agent_hooks.enabled("codex"))

    def test_not_installed(self):
        self.assertEqual(agent_hooks.status()[0]["installed"], False)
        ok, message = agent_hooks.set_agent("claude", True)
        self.assertFalse(ok)
        self.assertIn("No está instalado", message)

    def test_commands_behind_wrappers(self):
        for command, owner in (
            ("cd /tmp && git clone https://github.com/a/b x", "a/b"),
            ("env FOO=1 git clone --depth 1 https://github.com/a/b x", "a/b"),
            ("command git -C /tmp clone https://github.com/alguien/b", "alguien/b"),
            ("bash -c 'git clone https://github.com/alguien/b x'", "alguien/b"),
            ("gh repo clone alguien/b", "alguien/b"),
        ):
            with self.subTest(command=command):
                found = agent_hooks.find_clone(command)
                self.assertIsNotNone(found)
                self.assertIn(owner, found[0])
        self.assertIsNone(agent_hooks.find_clone("npm test"))
        self.assertIsNone(agent_hooks.find_clone("git status"))
        self.assertIsNone(agent_hooks.find_clone("echo clone"))

    def test_check_trusted_and_unknown(self):
        self.write("Library/Application Support/MacCodeGuard/git-clone-prompt", "on\n")
        with mock.patch.dict(os.environ, {"HOME": str(self.home)}):
            self.assertIn("mac-code-guard", agent_hooks.check_command("claude", "git clone https://github.com/a/b"))
            agent_hooks._data  # existe
            from clone_guard import trust
            self.assertTrue(trust("github.com", "a"))
            self.assertEqual(agent_hooks.check_command("claude", "git clone https://github.com/A/b"), "")
            self.assertEqual(agent_hooks.check_command("claude", "git clone ./local"), "")
            self.assertIn("mac-code-guard", agent_hooks.check_command("claude", "git clone"))


if __name__ == "__main__":
    unittest.main()
