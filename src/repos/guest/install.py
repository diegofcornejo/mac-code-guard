"""El plan de la instalación: qué carpetas se instalan y con qué gestor, sin ejecutar nada.

El inventario (guest/packages.py, tarea 4) ya supo qué gestor fija cada lista o cada package.json y
dejó en `manifest` de dónde sale cada paquete. Aquí solo se elige dónde instalar: la raíz si ahí hay
un manifiesto de JavaScript, o hasta tres subcarpetas en orden estable, y se señala lo que queda
fuera como «No revisado». Sin JavaScript no se instala nada.
"""
from typing import NamedTuple, Tuple

from guest.packages import Entry, Inventory, JS

MAX_ROOTS = 3


class Root(NamedTuple):
    folder: str    # "" para la raíz del proyecto
    manager: str   # npm, pnpm, yarn o bun


class InstallPlan(NamedTuple):
    roots: Tuple[Root, ...]
    applies: bool              # False si el proyecto no es de JavaScript
    left_out: Tuple[str, ...]  # carpetas de JavaScript que quedaron fuera (más de tres)


def _manager_of(manifest: str) -> str:
    """El gestor que indica la lista, o npm si no lo dice. El `packageManager` de un package.json sin
    lista ya se comprobó en el inventario pero no se exporta: sin una lista, se instala con npm."""
    return JS.get(manifest.rpartition("/")[2], "npm")


def roots(inventory: Inventory) -> InstallPlan:
    if type(inventory) is not Inventory:
        raise ValueError
    folders = {}
    for entry in inventory.entries:
        if type(entry) is not Entry or entry.ecosystem != "npm":
            continue
        manifest = entry.manifest
        if type(manifest) is not str or "\0" in manifest:
            continue
        folders.setdefault(manifest.rpartition("/")[0], _manager_of(manifest))
    if not folders:
        return InstallPlan((), False, ())
    ordered = sorted(folders)
    # La raíz manda: si ahí hay JavaScript, se instala solo ahí, como lo haría la persona.
    chosen = [""] if "" in ordered else ordered[:MAX_ROOTS]
    left_out = tuple(folder for folder in ordered if folder not in chosen)
    return InstallPlan(tuple(Root(folder, folders[folder]) for folder in chosen), True, left_out)
