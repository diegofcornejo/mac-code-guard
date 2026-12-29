"""Lo que quedó instalado en node_modules, para comparar con el inventario del repositorio.

Corre dentro de la VM como el usuario del proyecto. No sigue enlaces ni sale de la carpeta, y
devuelve solo datos acotados: nombre, versión, manifiesto y origen de cada paquete.

Uso: python3 -I -B installed.py CARPETA  (un JSON en la salida normal)
"""
import json
import os
import sys

MAX_PACKAGES = 20_000
MAX_MANIFEST = 200_000


def main():
    root = sys.argv[1]
    found = []
    seen = set()
    count = 0
    for base, dirs, files in os.walk(root, topdown=True, followlinks=False):
        dirs[:] = sorted(one for one in dirs if one != ".git" and not os.path.islink(os.path.join(base, one)))
        if "node_modules" not in base.split(os.sep):
            continue
        if "package.json" not in files:
            continue
        path = os.path.join(base, "package.json")
        try:
            info = os.lstat(path)
        except OSError:
            continue
        if not os.path.isfile(path) or os.path.islink(path) or info.st_size > MAX_MANIFEST:
            continue
        count += 1
        if count > MAX_PACKAGES:
            raise SystemExit("demasiados paquetes")
        try:
            with open(path, "rb") as stream:
                value = json.loads(stream.read(MAX_MANIFEST).decode("utf-8", "replace"))
        except Exception:
            continue
        if not isinstance(value, dict):
            continue
        name, version = value.get("name"), value.get("version")
        if not isinstance(name, str) or not isinstance(version, str) or not name or not version:
            continue
        if len(name) > 214 or len(version) > 128 or (name, version) in seen:
            continue
        seen.add((name, version))
        resolved = value.get("_resolved")
        origin = "registry"
        if isinstance(resolved, str) and resolved and not resolved.startswith("https://registry.npmjs.org/"):
            origin = "url"
        found.append({"name": name, "version": version,
                      "manifest": os.path.relpath(path, root), "origin": origin})
    sys.stdout.write(json.dumps(found))


if __name__ == "__main__":
    main()
