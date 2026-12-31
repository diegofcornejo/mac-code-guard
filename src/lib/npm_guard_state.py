"""Preferencia compartida por Ajustes y la Terminal. Solo «off» explícito apaga npm-guard."""
import os
import sys
from typing import Optional

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import store  # noqa: E402

FILE = "npm-guard-state"


def data_folder(home: Optional[str]) -> str:
    return os.path.join(os.path.expanduser("~") if home is None else home,
                        "Library", "Application Support", "MacCodeGuard")


def state(home: Optional[str] = None) -> str:
    try:
        value = store.read_only(data_folder(home), FILE, 1024)
    except (store.StoreError, OSError):
        return "on"
    return "off" if value == "off\n" else "on"


def set_enabled(on: bool, home: Optional[str] = None) -> None:
    store.Store(data_folder(home)).write(FILE, "on\n" if on else "off\n")


def main() -> int:
    args = sys.argv[1:]
    if args == ["state"]:
        print(state())
    elif args in (["enable"], ["disable"]):
        try:
            set_enabled(args == ["enable"])
        except (store.StoreError, OSError):
            print("No se pudo guardar la preferencia de npm-guard.", file=sys.stderr)
            return 3
    else:
        print("Uso: npm_guard_state.py state|enable|disable", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
