"""Prepara y termina una actualización desde la ventana de mac-code-guard.

Uso:
  update_install.py prepare VERSIÓN   deja compilada la versión publicada en la caché del guard
  update_install.py finish VERSIÓN    termina la instalación: protecciones, vigilancia y comprobación

Habla JSON por la salida normal: {"ok": true, "stage": "..."} o {"ok": false, "message": "..."}.
No imprime lo que dicen git ni los scripts: la ventana muestra un resumen corto.
"""
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
SRC = os.path.dirname(HERE)
ROOT = os.path.dirname(SRC) if os.path.basename(SRC) == "src" else SRC
INSTALL = os.path.join(ROOT, "install")
VERSION_RE = re.compile(r"[0-9]{1,4}(\.[0-9]{1,4}){2}")
ORIGINS = {
    "https://github.com/diegofcornejo/mac-code-guard",
    "git@github.com:diegofcornejo/mac-code-guard",
}
MAX_DETAIL = 1500


def _home():
    return os.path.expanduser("~")


def _data():
    return os.path.join(_home(), "Library", "Application Support", "MacCodeGuard")


def _clean(text):
    """Lo que dicen git o los scripts, sin caracteres de control y con un límite."""
    out = []
    for char in str(text):
        code = ord(char)
        if char in "\n\t":
            out.append(char)
        elif code < 32 or code == 127:
            out.append("?")
        else:
            out.append(char)
    return "".join(out).strip()[:MAX_DETAIL]


def _fit(text):
    text = _clean(text)
    if len(text) > MAX_DETAIL:
        return text[:MAX_DETAIL]
    return text


def _answer(ok, message="", stage=""):
    payload = {"ok": bool(ok), "message": _clean(message)}
    if stage:
        payload["stage"] = stage
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()
    return 0 if ok else 1


def _fail(message):
    return _answer(False, message)


def _environment():
    env = {
        "PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
        "HOME": _home(),
        "USER": os.environ.get("USER", ""),
        "TMPDIR": os.environ.get("TMPDIR", "/tmp"),
        "LANG": "es_ES.UTF-8",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ASKPASS": "",
        "SSH_ASKPASS_REQUIRE": "never",
        "GCM_INTERACTIVE": "never",
    }
    if os.environ.get("SSH_AUTH_SOCK"):
        env["SSH_AUTH_SOCK"] = os.environ["SSH_AUTH_SOCK"]
    return env


def _run(words, timeout, cwd=None):
    """Corre un programa y devuelve (código, salida y errores juntos). No hereda el entorno de la Terminal."""
    try:
        done = subprocess.run(
            words, cwd=cwd, env=_environment(), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout,
        )
        return done.returncode, done.stdout.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        return 124, "No respondió a tiempo."
    except OSError as error:
        return 127, str(error)


def _git(clone, *args, timeout=180):
    return _run(["/usr/bin/git", "-C", clone, *args], timeout)


def _clone():
    try:
        with open(os.path.join(_data(), "config.json"), encoding="utf-8") as stream:
            config = json.load(stream)
    except (OSError, ValueError, RecursionError):
        return "", "No se sabe dónde está el clon. Vuelve a instalar mac-code-guard."
    path = config.get("clone") if isinstance(config, dict) else None
    if not isinstance(path, str) or not path.startswith("/") or "\0" in path:
        return "", "No se sabe dónde está el clon. Vuelve a instalar mac-code-guard."
    if not os.path.isdir(path):
        return "", "No se encontró el clon. Vuelve a instalar mac-code-guard desde el clon que tengas ahora."
    return path, ""


def _origin_ok(url):
    text = url.strip().rstrip("/")
    if text.endswith(".git"):
        text = text[:-4]
    return text.lower() in ORIGINS


def _file(path):
    try:
        with open(path, encoding="utf-8") as stream:
            return stream.read().strip()
    except OSError:
        return ""


def prepare(version):
    if not isinstance(version, str) or VERSION_RE.fullmatch(version) is None:
        return _fail("La versión no es válida.")
    clone, error = _clone()
    if error:
        return _fail(error)
    code, out = _git(clone, "remote", "get-url", "origin")
    if code != 0 or not _origin_ok(out):
        return _fail("El clon no viene del repositorio oficial de mac-code-guard.")
    code, out = _git(clone, "status", "--porcelain", "--untracked-files=all")
    if code != 0:
        return _fail("No se pudo revisar el estado del clon.")
    if out.strip():
        return _fail("El clon tiene cambios locales. Míralos con git status y descártalos o no actualices.")
    code, out = _git(clone, "fetch", "--quiet", "--tags", "origin")
    if code != 0:
        return _fail("No se pudo descargar la versión nueva: " + _fit(out))
    code, out = _git(clone, "rev-parse", "--verify", f"v{version}^{{commit}}")
    if code != 0 or not out.strip():
        return _fail(f"No se encontró la etiqueta v{version} en el clon.")
    code, out = _git(clone, "checkout", "--quiet", "--detach", f"v{version}")
    if code != 0:
        return _fail("No se pudo poner el clon en la versión publicada: " + _fit(out))
    if _file(os.path.join(clone, "VERSION")) != version:
        return _fail(f"El archivo VERSION del clon no dice {version}.")
    build = os.path.join(clone, "install", "build.zsh")
    code, out = _run(["/bin/zsh", "-f", build], 1200, cwd=clone)
    if code != 0:
        failed = _fit(out)
        return _fail("No se pudo compilar la versión nueva." + (("\n" + failed) if failed else ""))
    stage = os.path.join(_home(), "Library", "Caches", "mac-code-guard-build", "stage")
    if not os.path.isfile(os.path.join(stage, "install", "install-root.zsh")):
        return _fail("No se encontró el resultado compilado.")
    return _answer(True, stage=stage)


def finish(version):
    if not isinstance(version, str) or VERSION_RE.fullmatch(version) is None:
        return _fail("La versión no es válida.")
    if _file(os.path.join(ROOT, "VERSION")) != version:
        return _fail(f"La instalación no quedó en la versión {version}.")
    clone, error = _clone()
    if error:
        return _fail(error)
    setup = os.path.join(INSTALL, "setup-user.zsh")
    if not os.path.isfile(setup):
        return _fail("Falta install/setup-user.zsh en la instalación.")
    code, out = _run(["/bin/zsh", "-f", setup, "--clone", clone], 180, cwd=clone)
    if code != 0:
        return _fail("No se pudieron poner todas las protecciones:\n" + _fit(out))
    start = os.path.join(INSTALL, "start.zsh")
    if not os.path.isfile(start):
        return _fail("Falta install/start.zsh en la instalación.")
    code, out = _run(["/bin/zsh", "-f", start, "--no-bar"], 180)
    if code != 0:
        return _fail("No se pudo volver a encender la vigilancia:\n" + _fit(out))
    guardian = os.path.join(ROOT, "mac-code-guard.zsh")
    code, out = _run(["/bin/zsh", "-f", guardian, "--finish-install"], 200)
    if code != 0:
        return _fail("No se terminó la actualización:\n" + _fit(out))
    verify = os.path.join(clone, "install", "verify.zsh")
    if not os.path.isfile(verify):
        return _fail("Al clon le falta install/verify.zsh.")
    # El ícono viejo sigue abierto hasta el reinicio de abajo: verify no tiene que marcarlo como instalación rota.
    code, out = _run(["/bin/zsh", "-f", verify, "--bar-will-restart"], 180, cwd=clone)
    if code != 0:
        return _fail("La instalación quedó, pero la comprobación falló:\n" + _fit(out))
    if not _restart_bar():
        return _fail(f"mac-code-guard se actualizó a la versión {version}, pero no se pudo reiniciar la app para "
                     "mostrar la nueva. Ciérrala y vuelve a abrirla.")
    return _answer(True, f"mac-code-guard se actualizó a la versión {version}.")


def _restart_bar():
    """Reinicia el ícono después de actualizar, sin depender del código de la app que está corriendo.

    El script nuevo se lanza desacoplado y espera 2 segundos: así la app vieja ya pudo intentar su reinicio o
    cerrarse, y el script apaga el agente con `bootout` y lo carga con `bootstrap`. Si la app que corre es la
    1.5.x, su `kickstart -k` no sirve sobre el binario nuevo; esto sí.
    """
    script = os.path.join(ROOT, "restart-bar.zsh")
    if not os.path.isfile(script):
        return False
    try:
        subprocess.Popen(["/bin/sh", "-c", 'sleep 2; exec /bin/zsh -f "$1"', "sh", script], cwd="/",
                         env=_environment(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
        return True
    except OSError:
        return False


def main(argv):
    if len(argv) == 2 and argv[0] == "prepare":
        return prepare(argv[1])
    if len(argv) == 2 and argv[0] == "finish":
        return finish(argv[1])
    return _fail("Uso: update_install.py prepare|finish VERSION.")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
