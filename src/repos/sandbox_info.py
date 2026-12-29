"""El estado del sandbox para la ventana: qué motores hay y si la imagen está lista.

Uso: sandbox_info.py state|prepare
- state: un JSON con los motores, en el orden del diseño, y el elegido.
- prepare: arma la imagen del sandbox si falta y devuelve el estado nuevo. Lo que avanza va por la
  salida de errores, para que la ventana lo pueda mostrar.
"""
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE]

import apple_container  # noqa: E402
import agent_hooks  # noqa: E402
import clone_guard  # noqa: E402

ORDER = ("appleContainer", "colima", "podman", "dockerSandboxes", "dockerDesktop", "orbStack")


def _find(names):
    for name in names:
        for folder in ("/usr/local/bin", "/opt/homebrew/bin", "/usr/bin"):
            path = os.path.join(folder, name)
            if os.path.isfile(path) and os.access(path, os.X_OK):
                return path
        found = shutil.which(name)
        if found:
            return found
    return ""


def _apple():
    cli = apple_container.CLI(apple_container.IMAGE)
    version = cli.version()
    comparable = apple_container._comparable(version)
    usable = comparable is not None and comparable >= apple_container._comparable(apple_container.MIN_VERSION)
    image_ready = bool(usable and cli.image_ready(apple_container.IMAGE))
    return {"installed": bool(version), "version": version, "usable": bool(usable), "imageReady": image_ready}


def state():
    engines = {name: {"id": name, "installed": False, "version": "", "usable": False, "imageReady": False}
               for name in ORDER}
    if os.environ.get("MACGUARD_TEST_ROOT"):
        return {"v": 1, "engines": [engines[name] for name in ORDER], "chosen": "",
                "imageReady": False, "clonePrompt": False, "owners": [], "agents": []}
    apple = _apple()
    engines["appleContainer"].update(apple)
    engines["colima"].update({"installed": bool(_find(["colima"])), "usable": False})
    # Podman todavía no se conecta: en la ventana se muestra «Muy pronto».
    engines["podman"].update({"installed": bool(_find(["podman"]))})
    engines["dockerSandboxes"].update({"installed": bool(_find(["sbx"]))})
    engines["dockerDesktop"].update({"installed": bool(os.path.isdir("/Applications/Docker.app"))})
    engines["orbStack"].update({"installed": bool(os.path.isdir("/Applications/OrbStack.app"))})
    chosen = ""
    if apple["usable"]:
        chosen = "appleContainer"
    return {"v": 1, "engines": [engines[name] for name in ORDER], "chosen": chosen,
            "imageReady": bool(apple["usable"] and apple["imageReady"]),
            "clonePrompt": bool(clone_guard.enabled()), "owners": clone_guard.owners(),
            "agents": agent_hooks.status()}


def prepare():
    cli = apple_container.CLI(apple_container.IMAGE)
    registry = os.path.join(os.environ.get("TMPDIR", "/tmp"), "mac-code-guard-sandbox", "machines")
    engine = apple_container.AppleContainer(cli, registry)
    said = lambda text: print(text, file=sys.stderr, flush=True)
    try:
        ok = engine.prepare(said) is True
    except Exception:
        ok = False
    current = state()
    current["ok"] = bool(ok and current["imageReady"])
    return current


def main(argv):
    mode = argv[0] if len(argv) == 1 else ""
    if mode == "state":
        sys.stdout.write(json.dumps(state()) + "\n")
        return 0
    if mode == "prepare":
        result = prepare()
        sys.stdout.write(json.dumps(result) + "\n")
        return 0 if result["ok"] else 1
    sys.stderr.write("Uso: sandbox_info.py state|prepare\n")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
