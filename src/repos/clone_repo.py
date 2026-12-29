"""Clona el repositorio analizado y deja la rama en el commit que se revisó.

No ejecuta nada del repositorio: sin ganchos, sin filtros de Git LFS, sin submódulos y sin etiquetas. El árbol de
trabajo solo se saca en ese commit; si la rama avanzó, lo nuevo no se saca y se dice.

Uso: clone_repo.py DIRECCION RAMA COMMIT CARPETA_MADRE  (un JSON en la salida normal)
"""
import json
import os
import re
import shutil
import subprocess
import sys

SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
BRANCH = re.compile(r"[A-Za-z0-9._/-]{1,200}")
ADDRESS = re.compile(r"(?:https?://|ssh://|git@)[^\s\x00-\x1f]{1,490}")
SAFE_OPTIONS = [
    "-c", "core.hooksPath=/dev/null",
    "-c", "filter.lfs.smudge=",
    "-c", "filter.lfs.clean=",
    "-c", "filter.lfs.process=",
    "-c", "filter.lfs.required=false",
    "-c", "core.fsmonitor=false",
    "-c", "submodule.recurse=false",
    "-c", "protocol.file.allow=never",
]


def say(value):
    sys.stdout.write(json.dumps(value) + "\n")


def fail(message):
    say({"ok": False, "message": message})
    return 1


def repo_name(address):
    text = address.rstrip("/")
    if text.endswith(".git"):
        text = text[:-4]
    name = re.split(r"[/:]", text)[-1]
    name = "".join(ch for ch in name if ch.isalnum() or ch in "._-")
    return name or "repositorio"


def valid_branch(branch):
    if branch == "":
        return True
    if not BRANCH.fullmatch(branch) or branch.startswith("-") or branch.endswith("/") or ".." in branch:
        return False
    return "@{" not in branch


def run_git(args, cwd=None, timeout=600):
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin:/usr/sbin:/sbin"),
        "HOME": os.environ.get("HOME", ""),
        "LANG": "es_ES.UTF-8",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_LFS_SKIP_SMUDGE": "1",
    }
    for key in ("SSH_AUTH_SOCK", "USER", "LOGNAME"):
        if key in os.environ:
            env[key] = os.environ[key]
    command = ["git", *SAFE_OPTIONS, *args]
    try:
        done = subprocess.run(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return -1, "", ""
    return done.returncode, done.stdout.decode("utf-8", "replace"), done.stderr.decode("utf-8", "replace")


def main(argv):
    if len(argv) not in (4, 5):
        return fail("Faltan datos para clonar el repositorio.")
    address, branch, commit, parent = argv[:4]
    if not ADDRESS.fullmatch(address) or address.startswith("-"):
        return fail("La dirección del repositorio no sirve para clonarlo.")
    if not valid_branch(branch):
        return fail("La rama del análisis no sirve para clonarla.")
    if not SHA.fullmatch(commit) or not commit.strip("0"):
        return fail("La versión analizada no sirve para clonarla. Analiza el repositorio otra vez.")
    if not os.path.isabs(parent) or not os.path.isdir(parent):
        return fail("La carpeta elegida no existe.")
    if len(argv) == 5:
        target = argv[4]
        if not os.path.isabs(target) or os.path.dirname(target) != parent.rstrip("/"):
            return fail("La carpeta elegida no sirve para clonar el repositorio.")
        if os.path.basename(target) in ("", ".", ".."):
            return fail("La carpeta elegida no sirve para clonar el repositorio.")
    else:
        target = os.path.join(parent, repo_name(address))
    if os.path.lexists(target):
        return fail("Ya existe «" + os.path.basename(target) + "» en esa carpeta. Elige otra o quítala primero.")

    code, _, err = run_git(["-C", parent, "clone", "--no-checkout", "--no-recurse-submodules", "--no-tags",
                            "--", address, target])
    if code != 0:
        if os.path.isdir(target):
            shutil.rmtree(target, ignore_errors=True)
        if "already exists" in err:
            return fail("Ya existe una carpeta con ese nombre en esa ubicación.")
        return fail("No se pudo clonar el repositorio. Comprueba la dirección y tu conexión.")

    try:
        if branch:
            code, _, _ = run_git(["-C", target, "checkout", "-B", branch, commit])
        else:
            code, _, _ = run_git(["-C", target, "checkout", "--detach", commit])
        if code != 0:
            shutil.rmtree(target, ignore_errors=True)
            return fail("Ese commit ya no está en el repositorio. Analízalo otra vez.")
        code, out, _ = run_git(["-C", target, "rev-parse", "HEAD"])
        if code != 0 or out.strip() != commit:
            shutil.rmtree(target, ignore_errors=True)
            return fail("No se pudo dejar la copia en el commit analizado. Analiza el repositorio otra vez.")
    except Exception:
        shutil.rmtree(target, ignore_errors=True)
        return fail("No se pudo clonar el repositorio. Comprueba la dirección y tu conexión.")

    advanced = False
    if branch:
        code, out, _ = run_git(["-C", target, "rev-parse", "--verify", "--quiet", "refs/remotes/origin/" + branch])
        if code == 0 and out.strip() and out.strip() != commit:
            advanced = True
    message = "Se clonó en «" + target + "»."
    if advanced:
        message = ("Se clonó en «" + target + "» con la versión analizada. La rama avanzó: lo nuevo no está analizado "
                   "y llega con el siguiente git pull.")
    say({"ok": True, "folder": target, "advanced": advanced, "branch": branch, "message": message})
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
