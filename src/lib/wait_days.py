"""Cuántos días esperan npm, pnpm, bun y yarn antes de instalar una versión recién publicada. Los elige la persona.

El número está junto al programa instalado, donde solo root escribe: ningún programa acorta la espera sin la contraseña de
la Mac. Es una línea con uno de CHOICES. Que no exista son 7 días. Con cualquier otra cosa también son 7, y se dice por qué:
lo que no se entiende nunca es «sin espera».

`set` corre como root, desde wait-days.zsh. Por eso la ruta llega como argumento y no del entorno, y nada sigue enlaces.
Los archivos de npm, pnpm, bun y yarn los cambia después install/user_config.py, como la persona.

Uso: wait_days.py ARCHIVO show        imprime el número o, si el archivo está dañado, por qué no se puede usar
     wait_days.py ARCHIVO set DÍAS    lo cambia, también si está dañado
Sale con 1 si lo rechazó, 2 si el uso es incorrecto y 3 si no se pudo leer o guardar. El motivo sale en una línea.
"""
import os
import sys
from typing import Sequence, Tuple

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))  # con -I, Python no busca en la carpeta del programa

import own_list  # noqa: E402
from own_list import Change, ListError, SaveError, Unusable, UsageError, quote, read_file, save, turn  # noqa: E402

CHOICES = (1, 3, 7, 14, 30)
DEFAULT = 7
MAX_BYTES = 1024
WRITTEN = {f"{days}\n".encode(): days for days in CHOICES}  # letra por letra: cualquier otra cosa está dañada
LISTED = f"{', '.join(map(str, CHOICES[:-1]))} o {CHOICES[-1]}"


def days_text(days: int) -> str:
    return "1 día" if days == 1 else f"{days} días"


def read_days(path: str) -> Tuple[int, str]:
    """Los días, y por qué no se pudieron leer. Sin un motivo, el archivo está bien o no existe."""
    try:
        data = read_file(path, MAX_BYTES)[0]
    except FileNotFoundError:
        return DEFAULT, ""
    except Unusable as error:
        return DEFAULT, f"«{path}» {error}"
    if data not in WRITTEN:
        return DEFAULT, f"«{path}» no tiene uno de estos números: {LISTED}"
    return WRITTEN[data], ""


def set_days(path: str, text: str) -> None:
    if text not in map(str, CHOICES):
        raise ListError(f"No se cambió nada: {quote(text)} no es una espera de la lista. Puedes elegir {LISTED} días.")
    # El turno de la lista propia: la instalación lo toma antes de copiar lo que hay en etc/, y así sirve para los dos.
    with turn(os.path.join(os.path.dirname(path), "own-list")):
        save(Change(path, f"{text}\n".encode()))


def run(arguments: Sequence[str]) -> str:
    """Hace lo que dice la orden y devuelve lo que se imprime."""
    path, command, *rest = arguments if len(arguments) > 1 else ("", "")
    if command == "show" and not rest:
        days, reason = read_days(path)
        if reason:
            raise SaveError(reason)
        return f"{days}\n"
    if command == "set" and len(rest) == 1:
        own_list.ignore_signals()
        set_days(path, rest[0])
        return ""
    raise UsageError


if __name__ == "__main__":
    sys.exit(own_list.main(run, __doc__))
