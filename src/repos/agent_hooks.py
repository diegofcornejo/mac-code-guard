"""Los avisos previos de los agentes: comparten un solo programa y cada uno tiene su adaptador pequeño.

Lo que se agrega a la configuración de otro programa es solo lo nuestro, con una copia antes en respaldos/.
Si el archivo no se entiende, no se escribe: se dice qué agregar a mano. Al apagar el interruptor se quita
solo lo del guard.
"""
import json
import os
import shlex
import shutil
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))


def _data():
    return os.path.join(os.path.expanduser("~"), "Library", "Application Support", "MacCodeGuard")


def _home(*parts):
    return os.path.join(os.path.expanduser("~"), *parts)


def _code_root():
    installed = "/Library/Application Support/MacCodeGuard"
    if os.path.isfile(os.path.join(installed, "repos", "clone_guard.py")):
        return installed
    return os.path.abspath(os.path.join(HERE, "..", ".."))


def _python():
    saved = os.path.join(_code_root(), "etc", "python")
    try:
        with open(saved, encoding="utf-8") as stream:
            path = stream.read().strip()
        if path.startswith("/") and os.access(path, os.X_OK):
            return path
    except OSError:
        pass
    return "/Library/Developer/CommandLineTools/usr/bin/python3"


def hook_command(agent):
    script = os.path.join(_code_root(), "repos", "clone_guard.py")
    return " ".join(shlex.quote(part) for part in (_python(), "-I", "-B", script, "agent-check", agent))


def _contains_ours(command, agent):
    return isinstance(command, str) and hook_command(agent) in command


AGENTS = ("claude", "codex", "opencode", "copilot", "gemini", "pi")
NAMES = {"claude": "Claude Code", "codex": "Codex", "opencode": "OpenCode", "copilot": "Copilot",
         "gemini": "Gemini", "pi": "Pi"}

def _json_target(agent):
    if agent == "claude":
        return (_home(".claude", "settings.json"), "PreToolUse", "Bash")
    if agent == "codex":
        return (_home(".codex", "hooks.json"), "PreToolUse", "Bash")
    return None


def _which(names):
    for name in names:
        for folder in ("/usr/local/bin", "/opt/homebrew/bin", "/usr/bin"):
            path = os.path.join(folder, name)
            if os.path.isfile(path) and os.access(path, os.X_OK):
                return True
        if shutil.which(name):
            return True
    return False


def _gemini_targets():
    targets = []
    if os.path.isdir(_home(".gemini", "config")) or _which(["agy"]):
        targets.append((_home(".gemini", "config", "hooks.json"), "PreToolUse", "run_command"))
    if os.path.isfile(_home(".gemini", "settings.json")) or _which(["gemini"]):
        targets.append((_home(".gemini", "settings.json"), "BeforeTool", "run_shell_command"))
    return targets


def _targets(agent):
    if agent == "gemini":
        return _gemini_targets()
    if agent == "copilot":
        if not os.path.isdir(_home(".copilot")):
            return []
        folder = _home(".copilot", "hooks")
        return [(os.path.join(folder, "mac-code-guard.json"), "preToolUse", "bash")]
    target = _json_target(agent)
    if target is not None:
        if not os.path.isdir(os.path.dirname(target[0])):
            return []
        return [target]
    return []


def _plugin_path(agent):
    if agent == "opencode":
        return (_home(".config", "opencode", "plugins", "mac-code-guard.js"), [".config/opencode", ".opencode"])
    return (_home(".pi", "agent", "extensions", "mac-code-guard.ts"), [".pi"])


def _plugin_source(agent):
    script = shlex.quote(os.path.join(_code_root(), "repos", "clone_guard.py"))
    py = shlex.quote(_python())
    if agent == "opencode":
        return '''// mac-code-guard: pregunta antes de clonar un repositorio en un agente sin Terminal.
import { spawnSync } from "node:child_process";
const PY = %s;
const SCRIPT = %s;
const AGENT = "opencode";
function check(command) {
  if (typeof command !== "string" || !command.includes("clone")) return;
  const done = spawnSync(PY, ["-I", "-B", SCRIPT, "agent-check", AGENT],
    { input: JSON.stringify({ command, cwd: process.cwd() }), encoding: "utf8" });
  if (done.status !== 0) {
    let said = "";
    try { said = JSON.parse(done.stdout || "{}").reason || ""; } catch {}
    throw new Error(said || done.stderr.trim() || "mac-code-guard: no se clonó nada.");
  }
}
export const MacCodeGuard = async () => ({
  "tool.execute.before": async (input, output) => {
    const args = output && output.args ? output.args : {};
    check(args.command || args.cmd || args.script || "");
  },
});
''' % (json.dumps(py), json.dumps(script))
    return '''// mac-code-guard: pregunta antes de clonar un repositorio en Pi.
import { spawnSync } from "node:child_process";
const PY = %s;
const SCRIPT = %s;
export default function (pi) {
  pi.on("tool_call", async (event) => {
    const input = (event && (event.input || event.arguments)) || {};
    const command = input.command || input.cmd || "";
    if (typeof command !== "string" || !command.includes("clone")) return undefined;
    const done = spawnSync(PY, ["-I", "-B", SCRIPT, "agent-check", "pi"],
      { input: JSON.stringify({ command, cwd: process.cwd() }), encoding: "utf8" });
    if (done.status !== 0) {
      let reason = "";
      try { reason = JSON.parse(done.stdout || "{}").reason || ""; } catch {}
      return { block: true, reason: reason || done.stderr.trim() || "mac-code-guard: no se clonó nada." };
    }
    return undefined;
  });
}
''' % (json.dumps(py), json.dumps(script))


def _plugin_installed(agent):
    path, folders = _plugin_path(agent)
    return os.path.exists(path) or any(os.path.isdir(_home(folder)) for folder in folders)


def _read_json(path):
    with open(path, "rb") as stream:
        data = stream.read(4_000_000)
    value = json.loads(data.decode("utf-8"))
    if not isinstance(value, dict):
        raise ValueError
    return value


def _write_json(path, value):
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    temporary = os.path.join(folder, "." + os.path.basename(path) + "." + os.urandom(6).hex() + ".tmp")
    with open(temporary, "w", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    os.replace(temporary, path)


def _backup(path):
    folder = _data()
    backups = os.path.join(folder, "respaldos")
    try:
        os.makedirs(backups, mode=0o700, exist_ok=True)
        if os.path.isfile(path):
            name = os.path.basename(path) + "." + time.strftime("%Y%m%dT%H%M%S") + ".bak"
            shutil.copyfile(path, os.path.join(backups, name))
        return True
    except OSError:
        return False


def _hook_entry(agent):
    return {"type": "command", "command": hook_command(agent)}


def _install_json(path, event, matcher, agent):
    if os.path.islink(path):
        return False, "Es un enlace; no se toca."
    try:
        value = _read_json(path) if os.path.exists(path) else {}
    except Exception:
        return False, "No se entiende «%s». Agrega a mano el aviso de mac-code-guard." % path
    if not _backup(path):
        return False, "No se pudo guardar una copia de respaldo."
    hooks = value.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        return False, "No se entiende «%s». Agrega a mano el aviso de mac-code-guard." % path
    rows = hooks.setdefault(event, [])
    if not isinstance(rows, list):
        return False, "No se entiende «%s». Agrega a mano el aviso de mac-code-guard." % path
    found = False
    for row in rows:
        if not isinstance(row, dict):
            continue
        for item in row.get("hooks") or []:
            if isinstance(item, dict) and _contains_ours(item.get("command"), agent):
                found = True
    if not found:
        rows.append({"matcher": matcher, "hooks": [_hook_entry(agent)]})
    try:
        _write_json(path, value)
        return True, ""
    except OSError:
        return False, "No se pudo escribir «%s»." % path


def _remove_json(path, agent):
    if not os.path.isfile(path) or os.path.islink(path):
        return True, ""
    try:
        value = _read_json(path)
    except Exception:
        return False, "No se entiende «%s»." % path
    hooks = value.get("hooks")
    changed = False
    if isinstance(hooks, dict):
        for event, rows in list(hooks.items()):
            if not isinstance(rows, list):
                continue
            kept = []
            for row in rows:
                if isinstance(row, dict) and isinstance(row.get("hooks"), list):
                    items = [item for item in row["hooks"]
                             if not (isinstance(item, dict) and _contains_ours(item.get("command"), agent))]
                    if len(items) != len(row["hooks"]):
                        changed = True
                    if not items:
                        continue
                    row = {**row, "hooks": items}
                kept.append(row)
            if changed:
                if kept:
                    hooks[event] = kept
                elif event in hooks:
                    del hooks[event]
        if changed and not hooks:
            value.pop("hooks", None)
    if changed:
        if not _backup(path):
            return False, "No se pudo guardar una copia de respaldo."
        try:
            _write_json(path, value)
        except OSError:
            return False, "No se pudo escribir «%s»." % path
    return True, ""


def _plugin_enabled(agent):
    path, _ = _plugin_path(agent)
    try:
        with open(path, encoding="utf-8") as stream:
            return "clone_guard.py" in stream.read()
    except OSError:
        return False


PLUGIN_AGENTS = ("opencode", "pi")


def enabled(agent):
    if agent in PLUGIN_AGENTS:
        return _plugin_enabled(agent)
    targets = _targets(agent)
    if not targets:
        return False
    for path, _, _ in targets:
        try:
            value = _read_json(path)
        except Exception:
            continue
        hooks = value.get("hooks")
        if not isinstance(hooks, dict):
            continue
        for rows in hooks.values():
            for row in rows if isinstance(rows, list) else ():
                for item in row.get("hooks") if isinstance(row, dict) and isinstance(row.get("hooks"), list) else ():
                    if isinstance(item, dict) and _contains_ours(item.get("command"), agent):
                        return True
    return False


def _state():
    try:
        value = _read_json(os.path.join(_data(), "agents-state.json"))
        return value if isinstance(value, dict) else {}
    except Exception:
        return {}


def mark_seen(agent):
    try:
        folder = _data()
        os.makedirs(folder, mode=0o700, exist_ok=True)
        state = _state()
        state[agent] = int(time.time())
        _write_json(os.path.join(folder, "agents-state.json"), state)
    except Exception:
        pass


def ensure_seen(agent):
    if _state().get(agent):
        return
    mark_seen(agent)


def installed(agent):
    if agent in PLUGIN_AGENTS:
        return _plugin_installed(agent)
    if agent == "gemini":
        return bool(_gemini_targets()) or os.path.isdir(_home(".gemini"))
    if agent == "copilot":
        return os.path.isdir(_home(".copilot"))
    target = _json_target(agent)
    if target is not None:
        return os.path.isdir(os.path.dirname(target[0]))
    return False


def status():
    rows = []
    seen = _state()
    for agent in AGENTS:
        is_installed = installed(agent)
        is_enabled = is_installed and enabled(agent)
        approval = agent == "codex" and is_enabled and not seen.get("codex")
        rows.append({"id": agent, "name": NAMES[agent], "installed": is_installed, "enabled": is_enabled,
                     "needsApproval": bool(approval)})
    return rows


def set_agent(agent, on):
    if agent not in AGENTS:
        return False, "Agente desconocido."
    if not on:
        if agent in PLUGIN_AGENTS:
            path, _ = _plugin_path(agent)
            if os.path.isfile(path):
                if not _backup(path):
                    return False, "No se pudo guardar una copia de respaldo."
                try:
                    os.unlink(path)
                except OSError:
                    return False, "No se pudo quitar el aviso."
            return True, ""
        for path, _, _ in _targets(agent):
            ok, message = _remove_json(path, agent)
            if not ok:
                return False, message
        return True, ""
    if agent in PLUGIN_AGENTS:
        path, _ = _plugin_path(agent)
        if not _plugin_installed(agent):
            return False, "No está instalado."
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            if os.path.isfile(path) and not _backup(path):
                return False, "No se pudo guardar una copia de respaldo."
            with open(path, "w", encoding="utf-8") as stream:
                stream.write(_plugin_source(agent))
            return True, ""
        except OSError:
            return False, "No se pudo escribir el aviso."
    targets = _targets(agent)
    if not targets:
        if agent == "gemini" and os.path.isdir(_home(".gemini")):
            targets = [(_home(".gemini", "settings.json"), "BeforeTool", "run_shell_command")]
        else:
            return False, "No está instalado."
    for path, event, matcher in targets:
        ok, message = _install_json(path, event, matcher, agent)
        if not ok:
            return False, message
    return True, ""


# --- Leer lo que el agente quiere ejecutar ---

SHELLS = {"sh", "bash", "zsh", "dash", "fish", "ksh"}


def _tokens(text):
    try:
        return shlex.split(text, posix=True)
    except ValueError:
        return text.split()


def _git_clone_in(words):
    index = 0
    skip = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--super-prefix", "--attr-source"}
    while index < len(words):
        word = words[index]
        if word in skip:
            index += 2
            continue
        if word.startswith("-"):
            index += 1
            continue
        break
    if index >= len(words) or os.path.basename(words[index]) != "git":
        return None
    index += 1
    while index < len(words) and words[index].startswith("-"):
        if words[index] in skip:
            index += 2
        else:
            index += 1
    if index >= len(words) or words[index] != "clone":
        return None
    rest = words[index + 1:]
    takes = {"-b", "--branch", "--depth", "--origin", "-o", "--reference", "--reference-if-able",
             "--separate-git-dir", "--config", "-c", "--template", "--shallow-since", "--shallow-exclude",
             "--filter", "--jobs", "-j", "--upload-pack", "--server-option"}
    positional = []
    index = 0
    while index < len(rest):
        word = rest[index]
        if word == "--":
            positional.extend(rest[index + 1:])
            break
        if word in takes:
            index += 2
            continue
        if word.startswith("-"):
            index += 1
            continue
        positional.append(word)
        index += 1
    if not positional:
        return None
    return positional[0], positional[1] if len(positional) > 1 else ""


def _gh_clone_in(words):
    for index in range(len(words) - 2):
        if os.path.basename(words[index]) == "gh" and words[index + 1] == "repo" and words[index + 2] == "clone":
            rest = words[index + 3:]
            positional = [word for word in rest if not word.startswith("-")]
            if positional:
                repo = positional[0]
                directory = positional[1] if len(positional) > 1 else ""
                url = repo if ("://" in repo or "@" in repo) else "https://github.com/" + repo
                return url, directory
    return None


def find_clone(command):
    """(url, carpeta) de un git clone o gh repo clone, aunque venga detrás de cd, env, command o bash -c."""
    if not isinstance(command, str) or "clone" not in command:
        return None
    pieces = [command]
    seen = 0
    while pieces and seen < 20:
        seen += 1
        text = pieces.pop(0)
        if len(text) > 20_000:
            text = text[:20_000]
        for part in text.replace("&&", ";").replace("||", ";").replace("|", ";").split(";"):
            words = _tokens(part.strip())
            if not words:
                continue
            index = 0
            while index < len(words):
                word = words[index]
                if word in ("cd", "pushd", "popd"):
                    index += 1
                    continue
                if word in ("env", "command", "builtin", "nohup", "time", "sudo", "exec", "nice"):
                    index += 1
                    while index < len(words) and (words[index].startswith("-") or "=" in words[index]):
                        index += 1
                    continue
                if os.path.basename(word) in SHELLS and "-c" in words[index + 1:index + 4]:
                    where = words.index("-c", index + 1)
                    if where + 1 < len(words):
                        pieces.append(words[where + 1])
                    break
                sub = words[index:]
                found = _git_clone_in(sub) or _gh_clone_in(sub)
                if found is not None:
                    return found
                break
    return None


def remove_all():
    ok = True
    for agent in AGENTS:
        cleared, _ = set_agent(agent, False)
        ok = ok and cleared
    return ok


def check_command(agent, command):
    """Devuelve el motivo para detener el comando, o "" si pasa."""
    import clone_guard
    if not clone_guard.enabled():
        return ""
    found = find_clone(command)
    if found is None:
        if isinstance(command, str) and "clone" in command and ("git" in command or "gh repo" in command):
            found = ("", "")
        else:
            return ""
    raw_url, _ = found
    if raw_url:
        server, owner, url = clone_guard._url_parts(raw_url)
        if not server or not owner or server + "/" + owner.lower() in clone_guard.owners():
            return ""
    else:
        server = owner = url = ""
        words = command.strip().split()
        url = next((word for word in words if "clone" not in word and ("/" in word or "." in word)), "")
    return ("mac-code-guard: antes de clonar%s hay que preguntar a la persona, y aquí no hay una Terminal donde "
            "responder. Pregúntale si confía en ese dueño o si prefiere analizarlo primero. "
            "Para analizarlo: mac-code-guard --analyze-repo %s   ·   Para clonarlo una sola vez: "
            "MAC_CODE_GUARD_CLONE=once %s") % (
        " «%s», de %s," % (owner, server) if owner else "", url or "URL",
        command.strip()[:300] if isinstance(command, str) else "")


if __name__ == "__main__":
    arguments = sys.argv[1:]
    if arguments == ["remove-all"]:
        sys.exit(0 if remove_all() else 1)
    sys.stderr.write("Uso: agent_hooks.py remove-all\n")
    sys.exit(2)
