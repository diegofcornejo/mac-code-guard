"""Si mac-code-guard vigila tu navegador: la opción vive en la carpeta de datos de la persona y la vigilancia la lee en
cada vuelta. Apagada no se lee ningún navegador.

Solo cuenta como encendida si el archivo dice «on» exactamente, como lo escribe `enable`. Ausente, dañado, un enlace o
cualquier otra cosa es apagado. Cambiarla no pide la contraseña de administrador, y nada de aquí sigue enlaces.

Uso: browser_watch.py state     imprime on u off
     browser_watch.py enable    enciende la vigilancia de navegadores
     browser_watch.py disable   la apaga
Sale con 2 si el uso es incorrecto y 3 si no se pudo guardar.
"""
import os
import sys
from typing import Optional, Sequence

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))  # con -I, Python no busca en la carpeta del programa

import store  # noqa: E402

FILE = "browser-watch"
DATA = ("Library", "Application Support", "MacCodeGuard")
MAX_BYTES = 1024  # lo que se escribe es «on\n» u «off\n»: uno de verdad no pasa de ahí
USAGE = "Uso: browser_watch.py state|enable|disable"


def data_folder(home: Optional[str] = None) -> str:
    """La carpeta de datos de la persona. Sin `home`, la de quien corre."""
    return os.path.join(os.path.expanduser("~") if home is None else home, *DATA)


def state(home: Optional[str] = None) -> str:
    """«on» solo si el archivo dice «on». Ausente o cualquier otra cosa es «off»."""
    try:
        text = store.read_only(data_folder(home), FILE, MAX_BYTES)
    except (store.StoreError, OSError):
        return "off"
    return "on" if text == "on\n" else "off"


def set_enabled(on: bool, home: Optional[str] = None) -> None:
    """Escribe «on» u «off» en la carpeta de datos, sin contraseña de administrador."""
    store.Store(data_folder(home)).write(FILE, "on\n" if on else "off\n")


def main(arguments: Optional[Sequence[str]] = None) -> int:
    arguments = sys.argv[1:] if arguments is None else list(arguments)
    try:
        if arguments == ["state"]:
            output = state() + "\n"
        elif arguments == ["enable"]:
            set_enabled(True)
            output = ""
        elif arguments == ["disable"]:
            set_enabled(False)
            output = ""
        else:
            print(USAGE, file=sys.stderr)
            return 2
    except (store.StoreError, OSError) as error:
        print(f"browser_watch.py: {str(error) or type(error).__name__}", file=sys.stderr)
        return 3
    sys.stdout.buffer.write(output.encode("utf-8"))
    sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
