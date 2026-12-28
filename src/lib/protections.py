"""Sección 10: si siguen puestas las protecciones de npm, pnpm, bun y yarn en los archivos de la persona.

Los archivos tienen contraseñas: en un hallazgo van los nombres de las opciones, y nunca lo que hay escrito.

Uso: protections.py HOME [DÍAS [yarn]]   (escribe los hallazgos para read_findings)

DÍAS es la espera que eligió la persona. Sin DÍAS llama la vigilancia de la 1.1.0, que sigue en marcha hasta que termina la
actualización: son 7. Uno vacío no es lo mismo: quiere decir que no se pudo saber.
El archivo de yarn solo se mira con `yarn` al final: quien llama sabe si lo hay.
"""
import hashlib
import os
import re
import signal
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))  # con -I, Python no busca en la carpeta del programa

from advice import KEEP_AND_FIND_OUT, WHO_DID_IT  # noqa: E402
from config_readers import (  # noqa: E402
    FILES, NPM_BEFORE, NPM_SAFE, PNPM_STRICT, YARN_APPROVED, Document, Layout, NotUnderstood, Problem, Setting, Unreadable,
    approves_everyone, parse, read_file, settings,
)
from wait_days import CHOICES, DEFAULT, days_text  # noqa: E402

MAX_SECONDS = 30  # normalmente tarda menos de uno

# Las listas de paquetes que no esperan. Con nombres, son decisión de la persona.
LEFT_OUT = {"npm": "min-release-age-exclude", "pnpm": "minimumReleaseAgeExclude", "yarn": YARN_APPROVED}
INSTALL_AGAIN = "Vuelve a instalar mac-code-guard, que activa de nuevo esa protección."
NOT_YOU = f"Si no la quitaste tú, {WHO_DID_IT}"
WAIT = {  # el código, y cómo se dice lo que falta
    "npm": ("npm_age_missing", "falta «min-release-age={}»"),
    "pnpm": ("pnpm_age_missing", "falta «minimumReleaseAge: {}»"),
    "bun": ("bun_age_missing", "sección [install], falta «minimumReleaseAge = {}»"),
    "yarn": ("yarn_age_missing", "falta «npmMinimalAgeGate: {}»"),
}
SCRIPTS = {"npm": "strict-allow-scripts=true", "yarn": "enableScripts: false"}  # la segunda de `settings`


def add(level: str, code: str, subject: str, title: str = "", detail: str = "", action: str = "") -> None:
    fields = (level, "10", code, subject, title, detail, action)
    sys.stdout.buffer.write("".join(field + "\0" for field in fields).encode("utf-8", "backslashreplace"))
    sys.stdout.buffer.flush()


def is_enough(setting: Setting, layout: Layout) -> bool:
    entry = layout.found.get(setting.name)
    return entry is not None and entry.value is not None and setting.is_enough(entry.value)


def leaves_out_everyone(layout: Layout, name: str) -> bool:
    """Si la lista tiene un *, que vale por cualquier paquete, o si no se entiende."""
    if name == YARN_APPROVED:
        return approves_everyone(layout)
    entry = layout.found.get(name)
    if entry is None:
        return False
    texts = layout.lists.get(name, [entry.value])
    return any(text is None or "*" in one and not re.search(r"\w", one)
               for text in texts for one in re.split(r"[\s,]+", text or ""))


def no_longer_waits(part: str, days: int) -> str:
    """Con 7 es el texto de siempre: con otro, volvería a salir un aviso que la persona ya revisó."""
    if days == DEFAULT:
        return f"{part} ya no espera 7 días antes de instalar una versión nueva"
    return f"{part} ya no espera " + ("1 día, que es lo que elegiste" if days == 1 else f"los {days} días que elegiste")


def check(part: str, shown: str, layout: Layout, days: int) -> None:
    code, missing = WAIT[part]
    wait, *others = settings(part, days)
    if not is_enough(wait, layout):
        add("aviso", code, part, no_longer_waits(part, days),
            f"En {shown}{',' if part == 'bun' else ''} {missing.format(wait.value)} o tiene un valor menor.",
            f"{INSTALL_AGAIN} {'Para esperar menos, cámbialo en «Ajustes». ' if days > min(CHOICES) else ''}{NOT_YOU}")
    if part == "pnpm" and PNPM_STRICT in layout.found and layout.found[PNPM_STRICT].value != "true":
        add("aviso", "pnpm_wait_canceled", PNPM_STRICT,
            f"pnpm puede instalar una versión nueva sin esperar {days_text(days)}",
            f"En {shown}, «{PNPM_STRICT}» no está en «true». Así, si todas las versiones son nuevas, instala una igual.",
            f"Quita esa línea de {shown}. Si no la pusiste tú, {WHO_DID_IT}")
    if part in LEFT_OUT and leaves_out_everyone(layout, LEFT_OUT[part]):
        add("aviso", f"{part}_wait_canceled", LEFT_OUT[part],
            f"{part} no espera {days_text(days)} antes de instalar una versión nueva",
            f"En {shown}, «{LEFT_OUT[part]}» deja sin esperar a todos los paquetes, o no se entiende a cuáles.",
            f"Quita esa línea de {shown}, o pon ahí solo los nombres que quieras. Si no la pusiste tú, {WHO_DID_IT}")
    if part == "npm" and NPM_BEFORE in layout.found:
        add("aviso", "npm_wait_canceled", NPM_BEFORE, f"npm no espera {days_text(days)} antes de instalar una versión nueva",
            f"En {shown} está «{NPM_BEFORE}», que le gana a «min-release-age».",
            f"Quita esa línea de {shown}. Si no la pusiste tú, {WHO_DID_IT}")
    if part in SCRIPTS and not is_enough(others[0], layout):
        add("aviso", f"{part}_scripts_unguarded", part, f"{part} ya no bloquea los scripts de instalación sin aprobar",
            f"En {shown} falta «{SCRIPTS[part]}».", f"{INSTALL_AGAIN} {NOT_YOU}")
    for name, value in NPM_SAFE.items():
        if part == "npm" and name in layout.found and layout.found[name].value != value:
            add("aviso", "npm_scripts_allowed", name, "npm permite todos los scripts de instalación",
                f"En {shown}, «{name}» no está en «{value}».",
                f"Quita esa línea de {shown}. Si no la pusiste tú, {WHO_DID_IT}")


def main(home: str, days: int, has_yarn: bool) -> None:
    for part, name in FILES.items():
        if part == "yarn" and not has_yarn:
            continue
        shown = f"~/{name}"
        content = b""
        try:
            content = read_file(os.path.join(home, name)).content or b""
            check(part, shown, parse(part, Document(content)), days)
        except NotUnderstood as problem:
            # Los de npm y yarn van aparte: ahí están también los permisos de los scripts, que son parte de npm-guard.
            # Con la huella, si cambia vuelve a avisar aunque ya se haya revisado.
            add("aviso", f"{part}_settings_not_understood" if part in SCRIPTS else "settings_not_understood", shown,
                f"No se sabe si {part} sigue protegido",
                f"{shown}: {problem}. Huella del contenido: {hashlib.sha256(content).hexdigest()[:12]}.",
                f"Mira ese archivo. Si está bien, y tiene la espera de {days_text(days)} que puso mac-code-guard, marca "
                f"este aviso como revisado. Si no reconoces lo que dice, {KEEP_AND_FIND_OUT}")
        except Unreadable:
            add("aviso", "blocked", shown)  # read_findings pone los textos
        except Problem as problem:
            add("aviso", "blocked", shown, detail=f"{problem}.")


if __name__ == "__main__":
    days = sys.argv[2] if len(sys.argv) > 2 else str(DEFAULT)
    if len(sys.argv) < 2 or days not in map(str, CHOICES) or sys.argv[3:] not in ([], ["yarn"]):
        sys.exit("Uso: protections.py HOME [DÍAS [yarn]]")
    signal.alarm(MAX_SECONDS)  # lo corta el sistema: Python no puede hacerlo mientras espera un disco
    main(sys.argv[1], int(days), len(sys.argv) > 3)
