"""El estado del sandbox para la ventana: qué motores hay y si la imagen está lista.

Uso: sandbox_info.py state|prepare|engine ID
- state: un JSON con los motores, en el orden del diseño, y el elegido.
- prepare: enciende Apple container si está apagado, arma la imagen del sandbox si falta y devuelve el
  estado nuevo. Lo que avanza va por la salida de errores, para que la ventana lo pueda mostrar.
- engine: elige appleContainer o colima para los próximos análisis y preparaciones.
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
import colima  # noqa: E402
from engine import Unusable  # noqa: E402

ORDER = ("appleContainer", "colima", "podman")
CHOOSABLE = ("appleContainer", "colima")
ENGINE = "sandbox-engine"
RESERVE_DIR = "mac-code-guard-sandbox"


def preference():
    """El motor que eligió la persona, si es uno de los que se pueden usar."""
    try:
        value = (clone_guard.store().read(ENGINE, 64) or "").strip()
    except Exception:
        return ""
    return value if value in CHOOSABLE else ""


def set_preference(name):
    if name not in CHOOSABLE:
        return False
    try:
        clone_guard.store().write(ENGINE, name + "\n")
        return True
    except Exception:
        return False


def _order():
    pref = preference()
    return ([pref] if pref else []) + [name for name in CHOOSABLE if name != pref]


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
    reference = apple_container.image_reference()
    cli = apple_container.CLI(reference)
    version = cli.version()
    comparable = apple_container._comparable(version)
    usable = comparable is not None and comparable >= apple_container._comparable(apple_container.MIN_VERSION)
    running = bool(usable and cli.running())  # la versión contesta también con el servicio apagado
    image_ready = bool(running and cli.image_ready(reference))
    return {"installed": bool(version), "version": version, "usable": bool(usable), "running": running,
            "imageReady": image_ready}


def _colima():
    path = _find(["colima"])
    reference = apple_container.image_reference()
    cli = colima.CLI(reference)
    version = cli.version() if path else ""
    comparable = colima._comparable(version)
    usable = comparable is not None and comparable >= colima._comparable(colima.MIN_VERSION)
    image_ready = bool(usable and cli.image_ready(reference))
    # Colima no tiene un servicio que encender: cada análisis arranca su propia máquina.
    return {"installed": bool(path), "version": version, "usable": bool(usable), "running": bool(usable),
            "imageReady": image_ready}


def state():
    engines = {name: {"id": name, "installed": False, "version": "", "usable": False, "running": False,
                      "imageReady": False}
               for name in ORDER}
    if os.environ.get("MACGUARD_TEST_ROOT"):
        return {"v": 1, "engines": [engines[name] for name in ORDER], "chosen": "",
                "imageReady": False, "clonePrompt": False, "owners": [], "agents": []}
    apple = _apple()
    engines["appleContainer"].update(apple)
    colima_engine = _colima()
    engines["colima"].update(colima_engine)
    # Podman todavía no se conecta: en la ventana se muestra «Muy pronto».
    engines["podman"].update({"installed": bool(_find(["podman"]))})
    chosen = ""
    image_ready = False
    usable = {"appleContainer": apple["usable"], "colima": colima_engine["usable"]}
    ready = {"appleContainer": bool(apple["imageReady"]), "colima": bool(colima_engine["imageReady"])}
    for name in _order():
        if usable.get(name):
            chosen = name
            image_ready = ready[name]
            break
    return {"v": 1, "engines": [engines[name] for name in ORDER], "chosen": chosen,
            "imageReady": image_ready,
            "clonePrompt": bool(clone_guard.enabled()), "owners": clone_guard.owners(),
            "agents": agent_hooks.status()}


def _select():
    """El adaptador real del motor que se usaría, o None si no hay ninguno instalado y utilizable."""
    root = os.path.join(os.environ.get("TMPDIR", "/tmp"), RESERVE_DIR)
    def apple():
        return apple_container.AppleContainer(
            apple_container.CLI(apple_container.image_reference()), os.path.join(root, "machines"))
    def colima_adapter():
        return colima.Colima(colima.CLI(apple_container.image_reference()), os.path.join(root, "colima-machines"))
    adapters = {"appleContainer": apple, "colima": colima_adapter}
    for name in _order():
        engine = adapters[name]()
        try:
            engine.probe()
            return engine
        except Unusable:
            pass
    return None


def prepare():
    if os.environ.get("MACGUARD_TEST_ROOT"):
        current = state()
        current["ok"] = False
        return current
    engine = _select()
    said = lambda text: print(text, file=sys.stderr, flush=True)
    ok = False
    if engine is not None:
        try:
            ok = engine.prepare(said) is True
        except Exception:
            ok = False
    current = state()
    current["ok"] = bool(ok and current["imageReady"])
    return current


def chosen_name():
    """El nombre del motor que se usaría, sin preparar la imagen. Vacío si no hay ninguno."""
    if os.environ.get("MACGUARD_TEST_ROOT"):
        return ""
    for name in _order():
        if name == "appleContainer":
            version = apple_container.CLI(apple_container.image_reference()).version()
            comparable = apple_container._comparable(version)
            if comparable is not None and comparable >= apple_container._comparable(apple_container.MIN_VERSION):
                return "Apple container"
        elif name == "colima":
            if not _find(["colima"]):
                continue
            version = colima.CLI(apple_container.image_reference()).version()
            comparable = colima._comparable(version)
            if comparable is not None and comparable >= colima._comparable(colima.MIN_VERSION):
                return "Colima"
    return ""


def main(argv):
    mode = argv[0] if len(argv) == 1 else ""
    if mode == "state":
        sys.stdout.write(json.dumps(state()) + "\n")
        return 0
    if mode == "name":
        name = chosen_name()
        if name:
            sys.stdout.write(name + "\n")
        return 0
    if mode == "prepare":
        result = prepare()
        sys.stdout.write(json.dumps(result) + "\n")
        return 0 if result["ok"] else 1
    if mode == "engine" and len(argv) == 2:
        if not set_preference(argv[1]):
            sys.stderr.write("Uso: sandbox_info.py engine appleContainer|colima\n")
            return 2
        sys.stdout.write(json.dumps(state()) + "\n")
        return 0
    sys.stderr.write("Uso: sandbox_info.py state|name|prepare|engine ID\n")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
