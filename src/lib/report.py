"""Muestra en la Terminal los hallazgos de una revisión hecha a mano, o lo que se vigila, sin guardar nada.

Uso: report.py SECCIONES         (los hallazgos por stdin; SECCIONES son las que no se vieron completas)
     report.py --list [--json]   lo que se bloquea y se vigila, y de dónde viene cada cosa
Sale con 1 si hay alertas y con 5 si no las hay pero faltó algo por ver, o si la lista propia no se puede leer.
"""
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List

sys.path.insert(0, str(Path(__file__).resolve().parent))  # con -I, Python no busca en la carpeta del programa

from events import (  # noqa: E402
    MAX_TEXT, PLURALS, SEVERITY, Finding, group_by_key, parse_findings, safe_text, visible,
)
from own_list import FISH_FOLDER, DamagedList, OwnList, indicator, is_from_repository, load  # noqa: E402

SECTIONS = {
    1: "Red", 2: "Procesos", 3: "Arranque automático", 4: "Archivos de inicio de la terminal",
    5: "Puentes del navegador", 6: "Extensiones", 7: "Contactos del navegador", 8: "Archivos de malware",
    9: "Bloqueo en /etc/hosts", 10: "Gestores de paquetes", 11: "Otras familias de malware y tareas del editor",
    12: "Perfiles y políticas del navegador", 13: "Proxy, DNS, acceso remoto y certificados",
}
PERMISSION = (
    "Si macOS no deja leer algo, dale permiso a tu Terminal en Ajustes → Privacidad y seguridad → Acceso total al "
    "disco y vuelve a correr la revisión. La vigilancia usa el permiso de MacCodeGuard, así que quizá ella sí lo vea."
)


def indent(text: str) -> str:
    return "\n".join(f"  {line}" for line in visible(text).split("\n"))


def describe(finding: Finding) -> str:
    section = SECTIONS.get(finding.section, "")
    parts = [f"{finding.level.upper()} · {finding.section}. {section}"]
    parts += [indent(safe_text(text)[:MAX_TEXT]) for text in (finding.title, finding.detail) if text]
    if finding.action:
        parts.append(indent(f"Qué hacer: {finding.action[:MAX_TEXT]}"))
    return "\n".join(parts)


def summary(findings: List[Finding], incomplete: bool) -> str:
    levels = [finding.level for finding in findings]
    counts = [(level, levels.count(level)) for level in PLURALS if level in levels]
    found = ", ".join(f"{number} {level if number == 1 else PLURALS[level]}" for level, number in counts)
    if incomplete:
        return f"Resultado: {found or 'no se encontró nada'}, pero la revisión quedó incompleta."
    return f"Resultado: {found}." if found else "Todo limpio."


def watched_things() -> Dict[str, Any]:
    """Lo del repositorio y lo propio. Con la lista propia dañada, `error` dice por qué y falta lo de ella."""

    def entries(ours: Iterable[str], own: Iterable[str]) -> List[Dict[str, Any]]:
        return [{"value": value, "own": is_own} for values, is_own in ((ours, False), (own, True)) for value in values]

    own, error = OwnList((), ()), None
    try:
        own = load(os.environ["OWN_LIST"])
    except DamagedList as problem:
        error = str(problem)
    # Una versión nueva pudo traer algo que ya era propio: sale una sola vez.
    domains = [domain for domain in own.domains if not is_from_repository("domain", domain)]
    files = [f"~/{path}" for path in own.files if not is_from_repository("file", path)]
    return {
        "domains": entries(indicator("C2_DOMAINS"), domains),
        "files": entries((*(f"~/{path}" for path in indicator("STARTUP_FILES")), f"~/{FISH_FOLDER}/*.fish"), files),
        "traces": [*(f"~/{path}" for path in indicator("FAMILY_HOME_FILES")), *indicator("FAMILY_SYSTEM_FILES")],
        "error": error,
    }


def describe_things(things: Dict[str, Any]) -> str:
    width = min(60, max(len(entry["value"]) for entry in things["domains"] + things["files"]))
    blocks = []
    for title, name in (("Dominios que se bloquean", "domains"), ("Archivos de inicio que se vigilan", "files")):
        rows = [f"  {entry['value']:<{width}}  {'tuyo' if entry['own'] else 'del repositorio'}" for entry in things[name]]
        blocks.append("\n".join([title, *rows]))
    traces = [f"  {path}" for path in things["traces"]]
    blocks.append("\n".join(["Rastros de malware que se buscan, todos del repositorio", *traces]))
    if things["error"]:
        blocks.append(f"FALTA LO TUYO\n{indent(things['error'])}")
    return "\n\n".join(blocks)


def main() -> int:
    if sys.argv[1:] in (["--list"], ["--list", "--json"]):
        things = watched_things()
        text = describe_things(things) if len(sys.argv) == 2 else json.dumps(things, ensure_ascii=False)
        sys.stdout.buffer.write((text + "\n").encode("utf-8", "replace"))
        return 5 if things["error"] else 0
    if len(sys.argv) != 2:
        print(__doc__[__doc__.index("Uso:"):], end="", file=sys.stderr)
        return 2
    findings, understood = parse_findings(sys.stdin.buffer.read())
    grouped = sorted(group_by_key(findings).values(), key=lambda item: (SEVERITY[item.level], item.section))
    unseen = [finding for finding in grouped if finding.code == "blocked"]
    seen = [finding for finding in grouped if finding.code != "blocked"]
    incomplete = bool(sys.argv[1]) or not understood

    blocks = [describe(finding) for finding in seen]
    if unseen:
        places = "\n".join(f"- {safe_text(finding.title)} (sección {finding.section})" for finding in unseen)
        blocks.append(f"NO SE PUDO REVISAR\n{indent(places)}\n{indent(PERMISSION)}")
    blocks.append(summary(seen, incomplete))
    sys.stdout.buffer.write(("\n\n".join(blocks) + "\n").encode("utf-8", "replace"))
    if any(finding.level == "alerta" for finding in seen):
        return 1
    return 5 if incomplete else 0


if __name__ == "__main__":
    sys.exit(main())
