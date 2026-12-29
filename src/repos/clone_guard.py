"""La pregunta antes de clonar: si está activa, quién es el dueño, y lo que la Terminal necesita.

Uso:
  clone_guard.py enable | disable
  clone_guard.py status
  clone_guard.py decide git|gh ARGUMENTO…
  clone_guard.py trust SERVIDOR DUEÑO
  clone_guard.py last-report
  clone_guard.py get-install | set-install s|n
  clone_guard.py do-clone DIRECCION RAMA COMMIT CARPETA_MADRE [DESTINO]

`decide` escribe líneas sueltas (sin JSON, para zsh): `off`, `pass` o `prompt` y, si es `prompt`,
la dirección para analizar, el servidor, el dueño, el programa (`git` o `gh`) y la carpeta pedida.
"""
import json
import os
import re
import sys
from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.realpath(__file__))
SRC = os.path.dirname(HERE)
sys.path[:0] = [os.path.join(SRC, "lib"), HERE]

from store import Store  # noqa: E402

ENABLED = "git-clone-prompt"
OWNERS = "trusted-owners"
INSTALL = "repos-install"
HOST = re.compile(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?")
OWNER = re.compile(r"[A-Za-z0-9_.-]{1,100}")
CLEAN = re.compile(r"[\t\r\n\x00-\x1f\x7f]")


def folder():
    return os.path.join(os.path.expanduser("~"), "Library", "Application Support", "MacCodeGuard")


def store():
    path = folder()
    if not os.path.isdir(path):
        os.makedirs(path, mode=0o700, exist_ok=True)
    return Store(path)


def enabled():
    try:
        return (store().read(ENABLED, 16) or "").strip() == "on"
    except Exception:
        return False


def owners():
    try:
        raw = store().read(OWNERS, 64 * 1024) or ""
    except Exception:
        return []
    return [line.strip().lower() for line in raw.splitlines() if line.strip()]


def set_flag(on):
    try:
        if on:
            store().write(ENABLED, "on\n")
        else:
            store().remove(ENABLED)
        return True
    except Exception:
        return False


def _write_owners(current):
    try:
        if current:
            store().write(OWNERS, "\n".join(sorted(set(current))[:1000]) + "\n")
        else:
            store().remove(OWNERS)
        return True
    except Exception:
        return False


def trust(server, owner):
    if not HOST.fullmatch(server.lower()) or not OWNER.fullmatch(owner):
        return False
    key = server.lower() + "/" + owner.lower()
    current = owners()
    if key not in current:
        current.append(key)
    return _write_owners(current)


def untrust(server, owner):
    if not HOST.fullmatch(server.lower()) or not OWNER.fullmatch(owner):
        return False
    key = server.lower() + "/" + owner.lower()
    return _write_owners([one for one in owners() if one != key])


def _clean(text):
    return CLEAN.sub("", str(text))[:400]


def _url_parts(text):
    """(servidor, dueño, dirección para analizar). Vacío si es una carpeta local o no se entiende."""
    if not text or text.startswith(("-", ".", "/", "~")) or "://" not in text and "@" not in text:
        return "", "", ""
    if text.startswith("file://"):
        return "", "", ""
    if "://" in text:
        try:
            parts = urlsplit(text)
        except ValueError:
            return "", "", ""
        host = parts.hostname or ""
        path = parts.path
    else:
        match = re.match(r"^(?:[^@/\s]+@)?([^:/\s]+):(.+)$", text)
        if not match:
            return "", "", ""
        host, path = match.group(1), match.group(2)
    host = (host or "").lower()
    if not host or "." not in host or not HOST.fullmatch(host):
        return "", "", ""
    parts_path = [piece for piece in path.split("/") if piece]
    if not parts_path:
        return "", "", ""
    owner = parts_path[0]
    if len(parts_path) > 1 and parts_path[1].endswith(".git"):
        parts_path[1] = parts_path[1][:-4]
    if not owner or owner.startswith("."):
        return "", "", ""
    if "://" in text:
        try:
            parts = urlsplit(text)
            clean_path = "/" + "/".join(parts_path)
            url = f"{parts.scheme}://{host}{clean_path}"
            if text.endswith(".git"):
                url += ".git"
        except ValueError:
            return "", "", ""
    else:
        clean_path = "/".join(parts_path)
        url = f"https://{host}/{clean_path}"
        if text.endswith(".git"):
            url += ".git"
    return host, owner, url


def _git_clone(words):
    values = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--super-prefix",
              "--attr-source"}
    index = 0
    while index < len(words):
        word = words[index]
        if word in values:
            index += 2
            continue
        if word.startswith("-"):
            index += 1
            continue
        break
    if index >= len(words) or words[index] != "clone":
        return None
    rest = words[index + 1:]
    takes = {"-b", "--branch", "--depth", "--origin", "-o", "--reference", "--reference-if-able",
             "--separate-git-dir", "--config", "-c", "--template", "--shallow-since", "--shallow-exclude",
             "--filter", "--jobs", "-j", "--upload-pack", "--server-option"}
    positionals = []
    index = 0
    while index < len(rest):
        word = rest[index]
        if word == "--":
            positionals.extend(rest[index + 1:])
            break
        if word in takes:
            index += 2
            continue
        if word.startswith("-"):
            index += 1
            continue
        positionals.append(word)
        index += 1
    if not positionals:
        return None
    return positionals[0], positionals[1] if len(positionals) > 1 else ""


def _gh_clone(words):
    index = 0
    while index < len(words) and words[index] != "repo":
        index += 1
    if index + 1 >= len(words) or words[index + 1] != "clone":
        return None
    rest = words[index + 2:]
    takes = {"--upstream-remote-name"}
    positionals = []
    index = 0
    while index < len(rest):
        word = rest[index]
        if word == "--":
            break
        if word in takes:
            index += 2
            continue
        if word.startswith("-"):
            index += 1
            continue
        positionals.append(word)
        index += 1
    if not positionals:
        return None
    repo = positionals[0]
    directory = positionals[1] if len(positionals) > 1 else ""
    if "://" in repo or "@" in repo:
        url = repo
    else:
        url = "https://github.com/" + repo
    return url, directory


def decide(program, words):
    if program not in ("git", "gh"):
        return ["pass"]
    found = _git_clone(words) if program == "git" else _gh_clone(words)
    if found is None:
        return ["pass"]
    if not enabled():
        return ["off"]
    raw_url, directory = found
    server, owner, url = _url_parts(raw_url)
    if not server or not owner:
        return ["pass"]
    if server + "/" + owner.lower() in owners():
        return ["pass"]
    return ["prompt", _clean(url), _clean(server), _clean(owner), program, _clean(directory)]


def last_report():
    try:
        raw = store().read("repositories.json", 8_000_000)
        value = json.loads(raw or "")
        rows = value.get("reports") if isinstance(value, dict) else None
        for row in rows if isinstance(rows, list) else ():
            if not isinstance(row, dict) or row.get("v") != 1:
                continue
            conclusion = row.get("conclusion")
            address = row.get("address")
            if conclusion not in ("nothing", "review", "no") or not isinstance(address, str):
                continue
            return (conclusion, _clean(address), _clean(row.get("branch") or ""), _clean(row.get("commit") or ""))
    except Exception:
        pass
    return None


def _command_in(value, depth=0):
    if depth > 8:
        return ""
    if isinstance(value, dict):
        for key in ("command", "cmd", "script", "shell_command", "commandLine"):
            if isinstance(value.get(key), str):
                return value[key]
        for key in ("tool_input", "input", "args", "arguments", "parameters", "payload", "params", "event"):
            if key in value:
                found = _command_in(value[key], depth + 1)
                if found:
                    return found
        for one in value.values():
            if isinstance(one, str) and "clone" in one:
                return one
            found = _command_in(one, depth + 1)
            if found:
                return found
    elif isinstance(value, list):
        for one in value:
            found = _command_in(one, depth + 1)
            if found:
                return found
    return ""


def _agent_check(agent):
    import agent_hooks
    if agent not in agent_hooks.AGENTS:
        return 0
    try:
        raw = sys.stdin.buffer.read(200_000)
        value = json.loads(raw.decode("utf-8")) if raw.strip() else {}
    except Exception:
        value = {}
    command = _command_in(value)
    if agent == "codex":
        agent_hooks.ensure_seen(agent)
    if not isinstance(command, str) or "clone" not in command:
        return 0
    said = agent_hooks.check_command(agent, command)
    if not said:
        return 0
    reason = one = said
    if agent in ("claude", "codex"):
        payload = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                          "permissionDecisionReason": reason},
                   "permissionDecision": "deny", "permissionDecisionReason": reason, "reason": reason}
        sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
        return 0
    if agent == "copilot":
        sys.stdout.write(json.dumps({"permissionDecision": "deny", "permissionDecisionReason": reason,
                                     "reason": reason}, ensure_ascii=False) + "\n")
        return 0
    if agent == "gemini":
        sys.stdout.write(json.dumps({"decision": "deny", "reason": reason}, ensure_ascii=False) + "\n")
        return 0
    sys.stdout.write(json.dumps({"block": True, "reason": reason, "permissionDecision": "deny",
                                 "permissionDecisionReason": reason}, ensure_ascii=False) + "\n")
    return 2


def main(argv):
    if not argv:
        sys.stdout.write("")
        return 2
    command = argv[0]
    if command == "agent-check" and len(argv) == 2:
        return _agent_check(argv[1])
    if command in ("agent-enable", "agent-disable") and len(argv) == 2:
        import agent_hooks
        ok, message = agent_hooks.set_agent(argv[1], command == "agent-enable")
        sys.stdout.write(json.dumps({"ok": ok, "message": message}, ensure_ascii=False) + "\n")
        return 0 if ok else 1
    if command == "enable":
        ok = set_flag(True)
        sys.stdout.write(json.dumps({"ok": ok, "enabled": ok}) + "\n")
        return 0 if ok else 1
    if command == "disable":
        ok = set_flag(False)
        sys.stdout.write(json.dumps({"ok": ok, "enabled": False}) + "\n")
        return 0 if ok else 1
    if command == "status":
        sys.stdout.write(json.dumps({"enabled": enabled(), "owners": owners()}) + "\n")
        return 0
    if command == "trust" and len(argv) == 3:
        ok = trust(argv[1], argv[2])
        sys.stdout.write(json.dumps({"ok": ok}) + "\n")
        return 0 if ok else 1
    if command == "untrust" and len(argv) == 3:
        ok = untrust(argv[1], argv[2])
        sys.stdout.write(json.dumps({"ok": ok}) + "\n")
        return 0 if ok else 1
    if command == "decide" and len(argv) >= 2:
        for line in decide(argv[1], argv[2:]):
            sys.stdout.write(line + "\n")
        return 0
    if command == "last-report":
        found = last_report()
        if found is None:
            return 1
        for part in found:
            sys.stdout.write(part + "\n")
        return 0
    if command == "get-install":
        try:
            sys.stdout.write((store().read(INSTALL, 8) or "").strip() + "\n")
        except Exception:
            sys.stdout.write("\n")
        return 0
    if command == "set-install" and len(argv) == 2 and argv[1] in ("s", "n"):
        try:
            store().write(INSTALL, argv[1] + "\n")
            return 0
        except Exception:
            return 1
    if command == "do-clone" and len(argv) in (5, 6):
        import contextlib
        import io
        import clone_repo
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            done = clone_repo.main(list(argv[1:]))
        try:
            result = json.loads(buffer.getvalue())
        except ValueError:
            result = {"ok": False, "message": "No se pudo clonar el repositorio."}
        sys.stdout.write(str(result.get("message") or "No se pudo clonar el repositorio.") + "\n")
        return 0 if result.get("ok") else 1
    sys.stdout.write("")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
