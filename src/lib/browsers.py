"""Navegadores basados en Chromium: secciones 6, 7 y 12, y la parte de navegadores de la 2.

Lo que existe y no se pudo leer es `blocked`, y lo que se abrió y no se entiende, `damaged_browser_file`,
en cada sección que depende de eso. Con cualquiera de los dos, events.py no cierra las alertas abiertas.

Los indicadores llegan en variables de entorno, desde indicators.zsh, y la ruta de la lista propia, desde common.zsh.
Un contacto con un dominio de esa lista es un aviso y no una alerta: pudo ser antes de que la persona lo agregara.

Con --data, `check` guarda además browsers.json: cómo quedó cada navegador, para «Recomendaciones» de la ventana.

Uso: browsers.py roots --home H [--sys S]                  dónde guarda sus cosas cada navegador
     browsers.py flags --home H                            sección 2; por stdin, líneas de `ps`
     browsers.py check --home H [--sys S] [--baseline F] [--data D]   secciones 6, 7 y 12
     browsers.py baseline --home H [--sys S]               lo que hay hoy; sale con 1 si no pudo leer algo
"""
import argparse
import contextlib
import hashlib
import json
import os
import re
import signal
import sys
import time
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, NamedTuple, Optional, Set, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))  # con -I, Python no busca en la carpeta del programa

from advice import (  # noqa: E402
    ALERT_ACTION, ALERT_STEPS, FIND_OUT, IF_YOU_PUT_IT, KEEP_AND_FIND_OUT, NOT_ASKED, WHO_DID_IT,
)
from browser_files import (  # noqa: E402
    BROWSERS, SUPPORT, Browser, Damaged, Unreadable, child, parse_json, read_json, read_plist, subfolders,
)
from own_list import PLACE, DamagedList, load  # noqa: E402
from profiles import TEST_BROWSERS, Profiles, identify, kind_of, names_of  # noqa: E402
from store import Store, StoreError  # noqa: E402

OTHER_STORES = {"Arc", "Vivaldi", "Opera", "Dia"}  # sus tiendas usan direcciones que no conocemos

MAX_FINDINGS = 200  # de cada nivel: que haya muchos avisos no puede tapar una alerta
MAX_BLOCKED = 50
MAX_SECONDS = 20  # una revisión normal tarda menos de uno
STOP_SECONDS = 30  # si no se da cuenta sola, la corta el sistema
MAX_LISTED = 200  # letras que se muestran de lo que dice una política
MAX_COUNT = 100_000  # con un número mayor, la ventana no lee browsers.json

ALERT_UNLESS_YOURS = f"{IF_YOU_PUT_IT} o es de tu trabajo, {NOT_ASKED} Si no, {ALERT_STEPS}"
NOTICE = f"Si lo reconoces, márcalo como revisado. Si no, {KEEP_AND_FIND_OUT}"
TESTING = f"Es normal si tú o tu agente están probando una página web. Si no, {FIND_OUT}"


class Kind(NamedTuple):
    level: str
    section: Optional[int]  # None si puede ser de varias
    title: str
    action: str


KINDS = {
    "real_profile_debug": Kind(
        "alerta", 2, "Otro programa puede controlar un navegador con tus sesiones",
        f"Si lo abriste tú o tu agente, ciérralo y usa una carpeta de perfil nueva. Si no, {ALERT_STEPS}"),
    "empty_profile_debug": Kind(
        "aviso", 2, "Otro programa puede controlar un navegador con un perfil vacío", TESTING),
    "unknown_profile_debug": Kind(
        "aviso", 2, "Un programa tiene opciones para controlar un navegador", TESTING),
    "malware_extension": Kind(
        "alerta", 6, "Una extensión del navegador coincide con la de un malware conocido", ALERT_ACTION),
    "unpacked_extension": Kind(
        "alerta", 6, "Una extensión del navegador está cargada desde una carpeta, no desde la tienda",
        ALERT_UNLESS_YOURS),
    "powerful_extension": Kind(
        "aviso", 6, "Una extensión puede controlar el navegador y hablar con programas de la Mac", NOTICE),
    "c2_contact": Kind(
        "alerta", 7, "Tu navegador se conectó con un servidor de un malware conocido", ALERT_ACTION),
    "own_domain_contact": Kind(
        "aviso", 7, "Tu navegador se conectó con un dominio que está en tu lista",
        "Es normal si lo visitaste antes de agregarlo, o si es un subdominio, que no se bloquea. "
        f"Si no, {FIND_OUT}"),
    "sbs_contact": Kind(
        "aviso", 7, "Tu navegador se conectó con un sitio .sbs", NOTICE),
    "forced_extension": Kind(
        "alerta", 12, "Una política impuso una extensión en el navegador", ALERT_UNLESS_YOURS),
    "foreign_extension": Kind(
        "alerta", 12, "Una extensión del navegador no viene de la tienda", ALERT_UNLESS_YOURS),
    "unrecognized_extension": Kind(
        "aviso", 12, "No se reconoce de dónde viene una extensión del navegador", NOTICE),
    "new_extension": Kind(
        "aviso", 12, "Hay una extensión nueva en el navegador", NOTICE),
    "new_profile": Kind(
        "aviso", 12, "Hay un perfil nuevo en el navegador", NOTICE),
    "developer_mode": Kind(
        "aviso", 12, "El modo desarrollador de las extensiones está encendido",
        "Si no lo usas, apágalo en la página de extensiones del navegador. Si lo usas, márcalo como revisado."),
    "external_extension": Kind(
        "alerta", 12, "Un programa le ordenó al navegador instalar una extensión de fuera de la tienda",
        ALERT_UNLESS_YOURS),
    "unrecognized_external_extension": Kind(
        "aviso", 12, "Un programa le ordenó al navegador instalar una extensión de un sitio desconocido", NOTICE),
    "new_external_extension": Kind(
        "aviso", 12, "Un programa le ordenó al navegador instalar una extensión de la tienda", NOTICE),
    "forced_policy": Kind(
        "alerta", 12, "Una política obliga al navegador a instalar extensiones", ALERT_UNLESS_YOURS),
    "install_sources_policy": Kind(
        "alerta", 12, "Una política permite instalar extensiones de fuera de la tienda", ALERT_UNLESS_YOURS),
    "damaged_browser_file": Kind(
        "aviso", None, "No se entiende un archivo del navegador",
        "Si ya no usas ese navegador, puedes borrar su carpeta. Si lo usas, ábrelo y mira si todavía funciona. "
        f"Si no sabes por qué ese archivo está así, {WHO_DID_IT}"),
    "uncovered_browser": Kind(
        "info", 12, "Tienes un navegador que no está cubierto",
        "No tienes que hacer nada. Si puedes, usa un navegador basado en Chromium, como Chrome o Brave."),
}
LEVELS = ("alerta", "aviso", "info")


# --- Hallazgos ---


def clip(text: Any, size: int = 60) -> str:
    """Un texto que eligió otro: corto, en una línea y sin caracteres que engañen a la Terminal."""
    text = text if isinstance(text, str) else "?"
    safe = "".join(letter if letter.isprintable() else "?" for letter in text[:size])
    return safe + ("…" if len(text) > size else "")


def fingerprint(*parts: Any) -> str:
    """Una línea que cambia si cambia algo de eso, aunque no se muestre entero: así una alerta revisada vuelve a avisar."""
    digest = hashlib.sha256()
    for part in parts:  # de a una: una política puede ser muy larga
        digest.update((part if isinstance(part, str) else "").encode("utf-8", "replace") + b"\0")
    return f"\nHuella: {digest.hexdigest()[:12]}."  # en su propia línea: ahí no la oculta una credencial que esté antes


class OutOfTime(Unreadable):
    """Ya no se leyó: alguien llenó las carpetas para que la revisión no terminara."""

    reason = "la revisión tardó demasiado"


class State:
    """Cómo quedó un navegador. Sin el nombre de ninguna extensión: la ventana solo dice cuántas hay."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.profile = ""  # el que se está revisando
        self.profiles = self.extensions = 0
        self.is_closed = False  # está, y no se pudo ver qué perfiles tiene
        self.is_complete = True
        self.findings: List[Tuple[int, str, str, str]] = []  # sección, código, sujeto y perfil


class Report:
    """Imprime cada hallazgo como aparece: si la revisión no termina, lo que ya encontró no se pierde."""

    def __init__(self, home: str, system: str, is_silent: bool = False) -> None:
        self.home = home.rstrip("/")
        self.system = system.rstrip("/")  # vacío en una Mac real
        self.is_silent = is_silent
        self.counts = dict.fromkeys(LEVELS, 0)
        self.unseen: List[Tuple[int, str]] = []  # sección y lugar
        self.browsers = {browser.name: State(browser.name) for browser in BROWSERS}
        self.current: Optional[State] = None  # el que se está revisando. None: lo que pase vale para todos
        self.uncovered: List[str] = []

    def show(self, path: str) -> str:
        if path.startswith(self.home + "/"):
            path = "~" + path[len(self.home):]
        elif path.startswith(self.system + "/"):
            path = path[len(self.system):]
        return path.replace("\n", "\\n")

    def quote(self, text: Any, *files: str, size: int = 60) -> str:
        """Un texto que salió de esos archivos. Si se llegó a uno por un enlace no se muestra: puede ser protegido."""
        for path in files:
            base = self.home if path.startswith(self.home + "/") else self.system
            if os.path.realpath(path) != os.path.realpath(base or "/").rstrip("/") + path[len(base):]:
                return "(no se muestra)"
        return clip(text, size)

    def add(self, code: str, subject: str, detail: str, section: Optional[int] = None) -> None:
        """El sujeto identifica el problema, así que no puede cambiar entre revisiones."""
        kind = KINDS[code]
        section = section or kind.section
        self.counts[kind.level] += 1
        if self.counts[kind.level] > MAX_FINDINGS:
            self.blocked("todos los navegadores", section, reason=f"hay más de {MAX_FINDINGS} hallazgos")
            return
        self.write(kind.level, section, code, subject, kind.title, detail, kind.action)

    def not_seen(self, error: Unreadable, path: str, *sections: int) -> None:
        """Un archivo que no se pudo leer o entender, en cada sección que depende de él."""
        if not isinstance(error, Damaged):
            self.blocked(path, *sections, reason=error.reason if isinstance(error, OutOfTime) else "")
            return
        self.doubt()
        shown = self.show(path)
        for section in sections:
            detail = f"{shown} {error}, y no se pudo revisar. Si ahí hay un problema, no se puede ver."
            self.add("damaged_browser_file", shown, detail, section)

    def blocked(self, place: str, *sections: int, reason: str = "") -> None:
        """Sin motivo, es porque macOS no deja leerlo."""
        self.doubt()
        for section in sections:
            places = [seen for number, seen in self.unseen if number == section]
            if len(places) < MAX_BLOCKED and not any(f"{place}/".startswith(f"{seen}/") for seen in places):
                self.unseen.append((section, place))
                # read_findings pone los textos.
                self.write("aviso", section, "blocked", self.show(place), "", reason, "")

    def doubt(self) -> None:
        """Algo no se vio, así que la ventana no puede decir que ese navegador cumple."""
        for state in [self.current] if self.current else self.browsers.values():
            state.is_complete = False

    def write(self, *fields: Any) -> None:
        if self.current:
            self.current.findings.append((*fields[1:4], self.current.profile))
        if self.is_silent:
            return
        text = "".join(str(field).replace("\0", "?") + "\0" for field in fields)
        # Un nombre puede tener letras que no se pueden escribir en UTF-8, y no debe tapar los demás hallazgos.
        sys.stdout.buffer.write(text.encode("utf-8", "backslashreplace"))
        sys.stdout.buffer.flush()


# --- 6, 7 y 12. Extensiones, contactos, perfiles y políticas ---

BASELINE_MARK = "MARK browsers"
BUILT_IN_PROFILES = ("System Profile", "Guest Profile")  # los crea el navegador
STORE = re.compile(
    r"https://(clients2\.google\.com/service/update2/crx|edge\.microsoft\.com/extensionwebstorebase/v1/crx)")
EXTENSION_ID = re.compile(r"[a-p]{32}", re.I)  # el navegador ignora las entradas con otro nombre
ORIGINS = {
    1: "la instaló la persona", 2: "la agregó otro programa, desde un archivo",
    3: "la agregó otro programa", 6: "la agregó otro programa, desde otro sitio",
    10: "dice ser parte del navegador",
}
NETWORK_STATE = ("Network Persistent State", "Network/Network Persistent State")  # cambia con la versión


def strings(value: Any) -> List[str]:
    if isinstance(value, str):
        return [value]
    return [item for item in value if isinstance(item, str)] if isinstance(value, (list, dict)) else []


def host_of(server: Any) -> str:
    """«https://A.example:443» es «a.example»."""
    match = re.match(r"(?:\w+://)?([^/:]+)", server) if isinstance(server, str) else None
    return match[1].lower().rstrip(".") if match else ""


def is_in(domains: Iterable[str], host: str) -> bool:
    """Si es uno de esos dominios o un subdominio."""
    return any(f".{host}".endswith(f".{domain}") for domain in domains)


def is_attacker(host: str) -> bool:
    return is_in(os.environ["C2_DOMAINS"].lower().split(), host)


def contact_time(server: Dict[str, Any]) -> int:
    """Cuándo fue el último contacto, o 0 si no se sabe."""
    services = server.get("alternative_service")
    services = services if isinstance(services, list) else []
    stamps = strings([service.get("expiration") for service in services if isinstance(service, dict)])
    micros = max((int(stamp) for stamp in stamps if re.fullmatch(r"[0-9]{17}", stamp)), default=0)
    # Microsegundos desde 1601. Cloudflare anuncia HTTP/3 por 24 h: el contacto fue un día antes de que venza.
    return max(micros // 1_000_000 - 11_644_473_600 - 86_400, 0)


class Inventory:
    """Revisa todos los navegadores. `lines` es lo que hay hoy, para la línea base."""

    def __init__(self, report: Report, known: Iterable[str] = (), own_domains: Iterable[str] = ()) -> None:
        self.report = report
        self.known = set(known)
        self.own_domains = own_domains
        self.lines = [BASELINE_MARK]
        self.deadline = time.monotonic() + MAX_SECONDS

    def check_time(self) -> None:
        if time.monotonic() > self.deadline:
            raise OutOfTime

    def read(self, path: str) -> Optional[Dict[str, Any]]:
        self.check_time()
        return read_json(path)

    @contextlib.contextmanager
    def file(self, path: str, *sections: int) -> Iterator[None]:
        """Lo que falle con este archivo se informa en esas secciones, y la revisión sigue con los demás."""
        try:
            yield
        except Unreadable as error:
            self.report.not_seen(error, path, *sections)
        except (MemoryError, RecursionError):
            self.report.not_seen(Damaged(), path, *sections)

    def is_new(self, line: str) -> bool:
        self.lines.append(line)
        return BASELINE_MARK in self.known and line not in self.known

    def folders(self, browser: Browser) -> List[str]:
        """Donde cada navegador busca puentes y extensiones externas. La primera es la de la persona."""
        system = browser.system_folder or browser.folder
        return [f"{self.report.home}/{SUPPORT}/{browser.folder}",
                f"{self.report.system}/Library/{system}", f"{self.report.system}/{SUPPORT}/{system}"]

    def check(self) -> None:
        for browser in BROWSERS:
            state = self.report.current = self.report.browsers[browser.name]
            root = self.folders(browser)[0]
            try:
                folders = subfolders(root)
            except Unreadable:
                self.report.blocked(root, 6, 7, 12)
                state.is_closed, folders = True, []
            for folder in folders:
                profile = self.report.show(folder[len(root) + 1:])  # vacío si está en la raíz
                state.profile = clip(profile)
                self.check_profile(browser, folder, profile)
                self.check_contacts(browser, folder, profile)
            state.profile = ""
            self.check_external_files(browser)
        for browser in BROWSERS:  # al final: un plist hecho a propósito puede tardar 3 s
            self.report.current = self.report.browsers[browser.name]
            self.check_policies(browser)
        self.report.current = None
        self.check_uncovered()

    @staticmethod
    def where(browser: Browser, profile: str) -> str:
        return f"{browser.name} «{clip(profile)}»" if profile else browser.name

    def check_profile(self, browser: Browser, folder: str, profile: str) -> None:
        where, files, developer_mode = self.where(browser, profile), [], False
        extensions: Dict[str, Dict[str, Any]] = {}
        is_own, missing = profile not in BUILT_IN_PROFILES, 0
        for path in (f"{folder}/Preferences", f"{folder}/Secure Preferences"):
            with self.file(path, 6, 12):
                data = self.read(path)
                if data is None:
                    missing += 1
                    continue
                settings = child(data, "extensions", "settings")
                files.append(path)
                with contextlib.suppress(Damaged):  # el navegador ignora esa parte y usa el resto
                    developer_mode |= child(data, "extensions", "ui").get("developer_mode") is True
                for key, entry in settings.items():  # una extensión puede tener datos en los dos
                    if isinstance(entry, dict) and entry and EXTENSION_ID.fullmatch(key):
                        extensions[key] = {**extensions.get(key, {}), **entry}
        if is_own and missing < 2:  # también uno que no se pudo leer
            self.report.browsers[browser.name].profiles += 1
        if not files:
            return
        if is_own and self.is_new(f"PROF {browser.name}\t{profile}"):
            detail = f"{where} no estaba cuando se guardó la línea base."
            self.report.add("new_profile", f"{browser.name}\t{profile}", detail)
        if developer_mode:
            detail = f"{where} permite cargar extensiones que no vienen de la tienda."
            self.report.add("developer_mode", f"{browser.name}\t{profile}", detail)
        for key, entry in extensions.items():
            self.check_extension(browser, profile, key, entry, files)

    def check_extension(
        self, browser: Browser, profile: str, key: str, entry: Dict[str, Any], files: List[str],
    ) -> None:
        manifest = entry.get("manifest")
        manifest = manifest if isinstance(manifest, dict) else {}
        name = manifest.get("name") if isinstance(manifest.get("name"), str) else ""
        location = entry.get("location") if type(entry.get("location")) is int else None
        store_url = isinstance(manifest.get("update_url"), str) and bool(STORE.match(manifest["update_url"]))
        permissions = {*strings(manifest.get("permissions"))}
        with contextlib.suppress(Damaged):
            permissions.update(strings(child(entry, "active_permissions").get("api")))

        reasons = []  # código y motivo
        if re.search(os.environ["EXT_NAMES"], name, re.I):
            reasons.append(("malware_extension", "usa el nombre de la extensión de un malware conocido"))
        installed = bool(manifest) or location is not None  # si no, son restos de una que se quitó
        built_in = location == 5 or (location == 10 and store_url)
        if installed and not built_in:
            self.report.browsers[browser.name].extensions += profile not in BUILT_IN_PROFILES
            is_new = self.is_new(f"EXT {browser.name}\t{profile}\t{key}")
            if location == 4:
                reasons.append(("unpacked_extension", "está cargada sin empaquetar, desde una carpeta"))
            elif location == 8:
                reasons.append(("unpacked_extension", "se cargó al abrir el navegador, con --load-extension"))
            elif location in (7, 9):
                reasons.append(("forced_extension", "la impone una política, sin preguntarte"))
            elif not self.is_from_store(browser, location, entry, store_url):
                origin = ORIGINS.get(location, "no dice de dónde viene")
                if browser.name in OTHER_STORES or location == 10 or (browser.name == "Edge" and location == 1):
                    reasons.append(("unrecognized_extension", f"no se reconoce su tienda ({origin})"))
                else:
                    reasons.append(("foreign_extension", f"no viene de la tienda ({origin})"))
            if {"debugger", "nativeMessaging"} <= permissions:
                reasons.append((
                    "powerful_extension", "tiene permiso para controlar el navegador (debugger) "
                    "y hablar con programas de la Mac (nativeMessaging)"))
            if is_new and not reasons:
                reasons.append(("new_extension", "no estaba cuando se guardó la línea base"))
        if not reasons:
            return

        # Un solo hallazgo con todos los motivos. El primero de los más graves le da el código.
        code = min((code for code, _ in reasons), key=lambda code: LEVELS.index(KINDS[code].level))
        shown = self.report.quote(name, *files) or "sin nombre"
        detail = f"{self.where(browser, profile)} tiene la extensión «{shown}» ({key}): "
        detail += "; ".join(reason for _, reason in reasons) + "."
        # La carpeta de una que no está suelta dice la versión, y cambia cada vez que se actualiza.
        folder, address = entry.get("path") if location in (4, 8) else None, manifest.get("update_url")
        if folder is not None:
            detail += f" Carpeta: {self.report.quote(folder, *files, size=200)}"
        if KINDS[code].action == ALERT_UNLESS_YOURS:
            if address is not None:
                detail += f" Dirección: {self.report.quote(address, *files, size=200)}"
            detail += fingerprint(name, folder, address)
        self.report.add(code, f"{browser.name}\t{profile}\t{key}", detail)

    @staticmethod
    def is_from_store(browser: Browser, location: Optional[int], entry: Dict[str, Any], store_url: bool) -> bool:
        if location == 1 and entry.get("from_webstore") is True:
            return True
        # store_url sale del manifiesto, que lo escribe quien hizo la extensión: no basta para una que
        # instaló la persona (1). Pero from_webstore es solo de la tienda de Chrome, y Edge tiene la suya.
        return store_url and (location == 6 or (location == 1 and browser.name == "Edge"))

    def check_contacts(self, browser: Browser, folder: str, profile: str) -> None:
        contacts: Dict[str, Tuple[int, str]] = {}  # sitio: último contacto y archivo
        for path in (f"{folder}/{name}" for name in NETWORK_STATE):
            with self.file(path, 7):
                servers = child(self.read(path) or {}, "net", "http_server_properties").get("servers", [])
                if not isinstance(servers, list):
                    raise Damaged
                for server in servers:
                    host = host_of(server.get("server")) if isinstance(server, dict) else ""
                    if host.endswith(".sbs") or is_attacker(host) or is_in(self.own_domains, host):
                        contacts[host] = max(contacts.get(host, (0, "")), (contact_time(server), path))
        for host, (when, path) in contacts.items():
            subject = f"{browser.name}\t{profile}\t{host}"
            detail = f"{self.where(browser, profile)} se conectó con {self.report.quote(host, path, size=100)}."
            if is_attacker(host):
                if when:
                    last = time.strftime("%Y-%m-%d %H:%M", time.localtime(when))
                    detail += f" El último contacto fue cerca de {last}."
                self.report.add("c2_contact", subject, detail)
            elif is_in(self.own_domains, host):  # sin la hora: cada visita a un subdominio sería un aviso nuevo
                detail += " Está en tu lista, o es de un dominio que está ahí."
                self.report.add("own_domain_contact", subject, detail)
            else:
                detail += " Los servidores de un malware conocido también terminan en .sbs."
                self.report.add("sbs_contact", subject, detail)

    def check_external_files(self, browser: Browser) -> None:
        """Archivos con los que un programa le ordena al navegador instalar una extensión."""
        for folder in self.folders(browser):
            folder = f"{folder}/External Extensions"
            try:
                files = [path for path in subfolders(folder)[1:] if path.lower().endswith(".json")]
            except Unreadable:
                self.report.blocked(folder, 12)
                continue
            for path in files:
                with self.file(path, 12):
                    data = self.read(path) or {}
                    shown = self.report.show(path)
                    is_new = self.is_new(f"EXTF {shown}")
                    url = data.get("external_update_url")
                    detail = f"{shown} es para {browser.name}."
                    # Sin external_version, que cambia cada vez que se actualiza el programa.
                    told = detail
                    for label, name in (("Archivo", "external_crx"), ("Dirección", "external_update_url")):
                        if name in data:
                            told += f" {label}: {self.report.quote(data[name], path, size=200)}"
                    told += fingerprint(data.get("external_crx"), url)
                    if "external_crx" in data:
                        self.report.add("external_extension", shown, told)
                    elif url and not (isinstance(url, str) and STORE.match(url)):
                        if browser.name in OTHER_STORES:
                            self.report.add("unrecognized_external_extension", shown, detail)
                        else:
                            self.report.add("external_extension", shown, told)
                    elif is_new:
                        self.report.add("new_external_extension", shown, detail)

    def check_policies(self, browser: Browser) -> None:
        managed, user = f"{self.report.system}/Library/Managed Preferences", os.path.basename(self.report.home)
        for folder in (managed, f"{managed}/{user}", f"{self.report.home}/Library/Preferences"):
            path = f"{folder}/{browser.bundle_id}.plist"
            policies: Dict[str, Any] = {}
            settings = None
            with self.file(path, 12):
                self.check_time()
                policies = read_plist(path)
                settings = policies.get("ExtensionSettings")
                if isinstance(settings, str):  # macOS también la acepta como texto JSON
                    settings = parse_json(settings)
            # Si solo falla ExtensionSettings, el navegador aplica las demás.
            forced = [  # como en ExtensionInstallForcelist: la extensión y de dónde sale
                ";".join([key, *strings(value.get("update_url"))]) for key, value in settings.items()
                if isinstance(value, dict) and value.get("installation_mode") in ("force_installed", "normal_installed")
            ] if isinstance(settings, dict) else []
            for code, name, values in (
                ("forced_policy", "ExtensionInstallForcelist", policies.get("ExtensionInstallForcelist")),
                ("forced_policy", "ExtensionSettings", forced),
                ("install_sources_policy", "ExtensionInstallSources", policies.get("ExtensionInstallSources")),
            ):
                if values:
                    with self.file(path, 12):
                        subject = f"{self.report.show(path)} {name}"
                        values = sorted(strings(values))  # en otro orden es la misma política
                        # Uno más de cada cosa, para que se note que no está completo.
                        listed = ", ".join(text[:MAX_LISTED + 1] for text in values[:MAX_LISTED + 1])
                        listed = self.report.quote(listed, path, size=MAX_LISTED)
                        self.report.add(code, subject, f"{subject}, para {browser.name}: {listed}{fingerprint(*values)}")

    def check_uncovered(self) -> None:
        for name, path in (("Firefox", f"{SUPPORT}/Firefox/Profiles"), ("Safari", "Library/Safari/History.db")):
            try:
                os.stat(f"{self.report.home}/{path}")
            except PermissionError:  # sin el permiso no se sabe si se usa, pero está
                self.report.uncovered.append(name)
            except (OSError, ValueError):
                continue
            else:
                self.report.uncovered.append(name)
                detail = f"mac-code-guard no revisa las extensiones ni los contactos de {name}."
                self.report.add("uncovered_browser", name, detail)


# --- Lo que se guarda para la ventana ---

CONTROL = re.compile(r"[\0-\x08\x0b-\x1f\x7f]")


def key_in_open_json(section: int, code: str, subject: str) -> str:
    """La clave que events.py le pone a ese hallazgo."""
    from events import key_of  # tarda 20 ms, y casi siempre no hay ninguno

    # A él le llega así: `write` cambia lo que no cabe en UTF-8 y `finding`, en common.zsh, los caracteres de control.
    return key_of(section, code, CONTROL.sub("?", subject.encode("utf-8", "backslashreplace").decode()))


def save_state(data: str, report: Report) -> None:
    """Solo los navegadores que la persona tiene. Si no se puede guardar, la revisión vale igual."""
    browsers = [{
        "name": state.name, "profiles": min(state.profiles, MAX_COUNT), "extensions": min(state.extensions, MAX_COUNT),
        "complete": state.is_complete,
        "findings": [
            {"key": key_in_open_json(section, code, subject), "code": code, "profile": profile}
            for section, code, subject, profile in state.findings
        ],
    } for state in report.browsers.values() if state.profiles or state.is_closed]
    text = json.dumps({"at": int(time.time()), "browsers": browsers, "uncovered": report.uncovered}, ensure_ascii=False)
    with contextlib.suppress(StoreError, OSError):
        Store(data).write("browsers.json", text + "\n")


# --- 2. Navegadores que otro programa puede controlar ---

PS_LINE = re.compile(rb" *([0-9]+) +[0-9]+ +[^ ]+ +(.{16}) (.*)", re.S)  # pid, ppid, stat, ucomm y command


def check_flags(report: Report, lines: Iterable[bytes]) -> None:
    option = re.compile(f"(?={os.environ['BROWSER_FLAGS']})")  # así encuentra también las que van seguidas
    profiles = Profiles(report.home)
    found: Dict[Tuple[str, str], Tuple[str, Set[str], Set[str]]] = {}  # programa y tipo de perfil: pid, opciones y nombres
    for line in lines:
        text = line.rstrip(b"\n").decode("utf-8", "surrogateescape")
        options = {f"--{match[1]}" for match in option.finditer(text)}
        if not options:
            continue
        pid, executable = "?", "un programa"
        match = PS_LINE.fullmatch(line.rstrip(b"\n"))
        if match:
            pid, executable = match[1].decode(), match[2].decode("utf-8", "replace").strip()
        program = identify(executable)
        kind = kind_of(program, text, profiles)
        if kind == "empty" and program in (*TEST_BROWSERS, "Chromium"):  # Playwright trae su propio Chromium
            continue
        same = found.setdefault((program, kind), (pid, set(), set()))
        same[1].update(options)
        same[2].update(names_of(executable, text))

    for (program, kind), (pid, options, names) in found.items():
        # Sin la carpeta ni el puerto: cada corrida de pruebas usa otros, y sería un aviso nuevo cada vez.
        who = f"{clip(' o '.join(sorted(names)))} (pid {pid})"
        report.add(f"{kind}_profile_debug", program, {
            "real": f"{who} está abierto con {', '.join(sorted(options))} y usa tu perfil real, una copia de él "
                    "o uno que no se pudo comprobar. Así se roban las sesiones sin saber las contraseñas.",
            "empty": f"{who} está abierto con opciones para controlarlo, pero su perfil no tiene tus sesiones.",
            "unknown": f"{who} tiene opciones para controlar un navegador, y no se sabe qué perfil usa.",
        }[kind])


# --- Órdenes ---

INDICATORS = ("C2_DOMAINS", "EXT_NAMES", "BROWSER_FLAGS", "OWN_LIST")


def load_own_domains(report: Report) -> Tuple[str, ...]:
    try:
        return load(os.environ["OWN_LIST"]).domains
    except DamagedList as error:
        report.blocked(PLACE, 7, reason=error.reason)
        return ()


def main() -> int:
    parser = argparse.ArgumentParser(usage=__doc__)
    parser.add_argument("command", choices=("roots", "flags", "check", "baseline"))
    parser.add_argument("--home", required=True)
    parser.add_argument("--sys", default="")
    parser.add_argument("--baseline", default=os.devnull)
    parser.add_argument("--data", default="")
    options = parser.parse_args()
    missing = [name for name in INDICATORS if not os.environ.get(name)]
    if missing:  # sin ellos, una Mac infectada parecería limpia
        sys.exit(f"browsers.py: faltan indicadores: {', '.join(missing)}")

    signal.alarm(STOP_SECONDS)
    report = Report(options.home, options.sys, is_silent=options.command == "baseline")
    if options.command == "flags":
        check_flags(report, sys.stdin.buffer)
        return 0
    own_domains = load_own_domains(report) if options.command == "check" else ()
    with open(options.baseline, encoding="utf-8", errors="replace") as file:
        inventory = Inventory(report, file.read().split("\n"), own_domains)
    if options.command == "roots":
        print("\n".join(folder for browser in BROWSERS for folder in inventory.folders(browser)))
        return 0
    try:
        inventory.check()
    except (MemoryError, RecursionError):  # no se pierde lo que ya se encontró
        report.current = None
        report.blocked("todos los navegadores", 6, 7, 12, reason="la revisión falló")
    if options.command == "baseline":
        sys.stdout.buffer.write("".join(line + "\n" for line in inventory.lines).encode("utf-8", "replace"))
        return 1 if report.unseen else 0
    if options.data:
        save_state(options.data, report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
