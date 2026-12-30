"""Escribe otra vez las listas de src/repos/data con las que se miran los dominios de un repositorio, y dice qué cambió.
Lo corre a diario el Action «Listas de dominios» (.github/workflows/lists.yml); no se instala. También se puede correr a
mano, como dice abajo.

    /usr/bin/python3 -I -B tools/update-domains.py
    /usr/bin/python3 -I -B tools/update-domains.py --osv

Con --osv además baja los reportes de malware de npm de OSV, unos 230 MB, y muestra los dominios que nadie revisó todavía.
No los agrega a known.txt: un dominio ahí hace que mac-code-guard diga «No lo clones (recomendación)», y los reportes también nombran sitios
que usa cualquiera. Quien los revisa pone cada uno en known.txt o en tools/osv-left-out.txt.
"""
import io
import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src/repos"), str(ROOT / "src/lib")]

from domains import MAX_SUFFIX, TooMuchWork, addresses_in, is_shared, kind_of, registrable  # noqa: E402
from download import download  # noqa: E402

DATA = ROOT / "src/repos/data"
LEFT_OUT = ROOT / "tools/osv-left-out.txt"
SUFFIXES = "https://publicsuffix.org/list/public_suffix_list.dat"
SERVERS = "https://data.iana.org/rdap/dns.json"
OSV = "https://osv-vulnerabilities.storage.googleapis.com/npm/all.zip"
MAX_LIST, MAX_OSV, MAX_REPORT = 5_000_000, 600_000_000, 3_000_000  # bytes
WAIT, WAIT_OSV = 60, 1800  # segundos
SHOWN = 10  # nombres que se escriben de cada cambio: todos están en `git diff`

RULE = re.compile(r"(?:!|\*\.)?(?:[a-z0-9_-]+\.){0,%d}[a-z0-9-]+" % (MAX_SUFFIX - 2))
ENDING = re.compile(r"[a-z0-9-]+")
SERVER = re.compile(r"https://[a-z0-9.-]+(?::\d+)?/(?:[\w.~-]+/)*", re.A)
VERSION = re.compile(r"[\w:.-]{1,40}", re.A)
REPORT = re.compile(r"(MAL-\d+-\d+)\.json", re.A)

MPL = """# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0. If a copy of the MPL was not
# distributed with this file, You can obtain one at https://mozilla.org/MPL/2.0/."""
CHANGED = ("# Sin sus comentarios, y con las letras que no son ASCII como se escriben en el DNS. La escribe "
           "tools/update-domains.py.")
HEADS = {
    "suffixes.txt": "# Terminaciones bajo las que cualquiera registra un dominio. Es la parte ICANN de la Public Suffix List,\n"
                    f"# {SUFFIXES}, versión {{version}}.\n{CHANGED}\n#\n{MPL}\n",
    "shared_hosting.txt": "# Alojamientos que dan un nombre a cualquiera. Es la parte privada de la Public Suffix List,\n"
                          f"# {SUFFIXES}, versión {{version}}.\n{CHANGED}\n#\n{MPL}\n",
    "rdap.txt": "# A quién se le pregunta la fecha de un dominio, según su terminación. Es la lista de IANA,\n"
                f"# {SERVERS}, versión {{version}}.\n"
                "# Sin los servidores que solo responden sin cifrar. La escribe tools/update-domains.py.\n",
}


def listed(file):
    return {line for line in file.read_text("utf-8").splitlines() if line and not line.startswith("#")}


def as_dns(rule):
    return ".".join(label if label.isascii() else "xn--" + label.encode("punycode").decode() for label in rule.split("."))


def version_of(text):
    if not VERSION.fullmatch(text):
        raise ValueError
    return text


def suffixes(raw):
    """La versión de la Public Suffix List, y las reglas de sus dos partes."""
    text = raw.decode("utf-8")
    rules = []
    for name in ("ICANN", "PRIVATE"):
        part = re.search(rf"===BEGIN {name} DOMAINS===(.*?)===END {name} DOMAINS===", text, re.S)[1]
        rules.append([as_dns(line.strip()) for line in part.splitlines() if line.strip() and not line.startswith("//")])
    if not all(RULE.fullmatch(rule) for part in rules for rule in part):
        raise ValueError
    return version_of(re.search(r"VERSION: (\S+)", text)[1]), rules


def servers(raw):
    """La versión de la lista de IANA, y la terminación y el servidor de cada línea."""
    data, found = json.loads(raw), {}
    for endings, urls in data["services"]:
        url = next((url for url in urls if url.startswith("https://")), None)
        if url and not (SERVER.fullmatch(url) and all(map(ENDING.fullmatch, endings))):
            raise ValueError
        found.update(dict.fromkeys(endings, url) if url else {})
    return version_of(data["publication"]), [f"{ending} {url}" for ending, url in sorted(found.items())]


def published(name, url, parse):
    """Lo que `parse` entiende de una lista. Si no se puede, el error dice cuál fue y por qué."""
    failed = "no se pudo bajar"
    try:
        raw = download(url, None, WAIT, MAX_LIST)
        failed = "no se entendió"
        return parse(raw)
    except Exception as error:
        raise ValueError(f"{failed} {name} ({reason(error)})") from error


def reason(error):
    return ascii(error)[:200]  # puede traer texto de quien contestó


def new_lists(folder):
    """El nombre, la versión y las líneas de cada lista. ValueError si a una le falta mucho de lo que tenía."""
    version, rules = published("la Public Suffix List", SUFFIXES, suffixes)
    dated, asked = published("la lista de IANA", SERVERS, servers)
    lists = [("suffixes.txt", version, rules[0]), ("shared_hosting.txt", version, rules[1]), ("rdap.txt", dated, asked)]
    for name, _, lines in lists:
        before = len(listed(folder / name))
        if len(lines) * 10 < before * 9:
            raise ValueError(f"a {name} le faltarían muchas líneas: tenía {before} y quedaría con {len(lines)}")
    return lists


def shown(names):
    return ", ".join(sorted(names)[:SHOWN]) + (", …" if len(names) > SHOWN else "")


def write(file, version, lines):
    before, now = listed(file), set(lines)
    both = ((now - before, "más"), (before - now, "menos"))
    changes = [f"{len(names)} de {what} ({shown(names)})" for names, what in both if names]
    file.write_text(HEADS[file.name].format(version=version) + "\n".join(lines) + "\n", "utf-8")
    print(f"{file.name}: {' y '.join(changes) or 'sin cambios'}")


# ---------- los reportes de OSV ----------
def whole(text):
    """Una dirección como era, sin lo que le ponen para que nadie la abra: hxxps://malo[.]com."""
    text = re.sub(r"\[\s*(?:\.|dot)\s*\]|\(\s*(?:\.|dot)\s*\)|\{\.\}", ".", text, flags=re.I)
    text = re.sub(r"\bh(?:xx|\*\*)p(s?)\b", r"http\1", text, flags=re.I)
    return text.replace("[:]", ":").replace("[/]", "/").replace("[://]", "://")


def indicators(report):
    """Los dominios y las direcciones que un reporte pone aparte. Cada fuente los guarda en un lugar distinto."""
    for part in (report, *report.get("affected", [])):
        about = part.get("database_specific") or {}
        for found in (about.get("iocs") or {}, about.get("indicators") or {}):
            stages = [stage.get("url") for stage in found.get("second_stage") or []]
            every = [*(found.get("domains") or []), *(found.get("urls") or []), *stages]
            yield from (one for one in every if isinstance(one, str))


def domains_in(report):
    """Los dominios principales de un reporte, sin los de un alojamiento compartido."""
    if report.get("withdrawn"):
        return set()
    texts = [one if "//" in one else f"https://{one}" for one in map(whole, indicators(report))]
    # En lo que se cuenta con palabras, a un nombre sin «https://» delante le pueden faltar los corchetes o ser código
    texts.append(whole(re.sub(r"(?<![/\w.@-])((?:[\w-]+\.)*[\w-]+\[\.\]\w+)", r"https://\1", report.get("details") or "")))
    names = {place.name for text in texts for place in addresses_in(text, "")}
    return {registrable(name) for name in names if not is_shared(name)} - {None}


def show_new(folder):
    """Muestra los dominios de OSV que no están en ninguna lista. ValueError si no se pudo leer."""
    reviewed = listed(folder / "known.txt") | listed(LEFT_OUT)
    found, unread, reports = {}, 0, 0
    with zipfile.ZipFile(io.BytesIO(download(OSV, None, WAIT_OSV, MAX_OSV))) as file:
        for entry in file.infolist():
            report = REPORT.fullmatch(entry.filename)
            if not report:
                continue
            reports += 1
            try:
                if entry.file_size > MAX_REPORT:
                    raise ValueError
                names = domains_in(json.loads(file.read(entry)))
            except (ValueError, AttributeError, TypeError, RecursionError, TooMuchWork):
                unread += 1
                continue
            for name in names:
                if not kind_of(name, reviewed):
                    found.setdefault(name, []).append(report[1])
    if not reports:
        raise ValueError("no tiene reportes")
    print(f"OSV: {reports} reportes, y {len(found)} dominios sin revisar")
    for name, ids in sorted(found.items()):
        print(f"  {name.replace('.', '[.]')}, en {len(ids)} ({ids[0]})")
    if unread:
        print(f"{unread} reportes no se pudieron leer")


def main(options, folder=DATA):
    if list(options) not in ([], ["--osv"]):
        print("Uso: update-domains.py [--osv]", file=sys.stderr)
        return 2
    try:
        lists = new_lists(folder)
    except Exception as error:  # noqa: BLE001  (con una lista a medias, un dominio se miraría mal)
        print(f"No se cambió nada: {error}", file=sys.stderr)
        return 1
    for name, version, lines in lists:
        write(folder / name, version, lines)
    try:
        if options:
            show_new(folder)
    except Exception as error:  # noqa: BLE001  (no haber leído no es que no haya nada nuevo)
        print(f"No se pudo leer OSV, y no se sabe si hay dominios nuevos: {reason(error)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
