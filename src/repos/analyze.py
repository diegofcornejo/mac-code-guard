"""La entrada de Terminal para analizar un repositorio, sin la lanzadora ni permisos.

`mac-code-guard --analyze-repo URL [--install] [--review-package-code]` analiza una dirección antes de clonarla, dentro de
una máquina desechable, y muestra el informe en la Terminal. Corre como la persona, desde la carpeta
protegida, nunca en la lanzadora (que tiene Acceso total al disco) ni con permisos de administrador.

Salidas:
  0    no se encontró nada sospechoso
  1    revisa antes
  2    no lo clones
  3    error sin informe (dirección inválida, sin motor, sin consentir un repositorio privado)
  130  cancelado, sin informe

El progreso y los avisos van por la salida de errores (stderr) y el informe por la salida normal
(stdout): así un programa puede leer el informe y la persona ve el avance por otro lado. La conclusión
se calcula en la Mac, con los datos ya validados, y no se rearma desde el texto; si el análisis
entregó un informe parcial, manda la conclusión, no un código genérico.
"""
import contextlib
import json
import os
import re
import shutil
import socket
import sys
import tempfile
import unicodedata
from datetime import date, datetime
from typing import NamedTuple, Optional, Sequence, Tuple

HERE = os.path.dirname(os.path.realpath(__file__))
SRC = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(SRC, "lib"), os.path.join(SRC, "npm-guard")]

import apple_container
import colima
import presentation
import proxy
import proxy_server
from address import Address, Refused, SITES, understand
from analysis import Request, Services, analyze
from engine import Unusable
from findings import conclude
from image import Image
from protocol import effective_missing
from session import RESERVE_DIR

EXIT_NOTHING = 0
EXIT_REVIEW = 1
EXIT_DO_NOT_CLONE = 2
EXIT_ERROR = 3
EXIT_CANCELLED = 130

CONCLUSION_CODES = {"nothing": EXIT_NOTHING, "review": EXIT_REVIEW, "no": EXIT_DO_NOT_CLONE}

USAGE = ("Uso: mac-code-guard --analyze-repo URL [--install] [--review-package-code] [--summary|--quiet|--verbose|"
         "--full|--json] [--severity critical|high|medium|low] [--no-color] [--no-icons]. URL es la página principal "
         "de un repositorio.")
NO_MOTOR = ("No hay un motor para analizar repositorios. Instala Apple container: es gratis, necesita un chip "
            "de Apple y macOS 26 o posterior, y macOS te pedirá la contraseña. También sirve Colima 0.10.3 o "
            "posterior, si ya lo tienes. Si ya lo tienes, falta preparar la imagen del sandbox. Mientras tanto, "
            "el resto de mac-code-guard sigue igual.")
NO_TERMINAL = ("No hay una Terminal donde responder, y sin consentir no se analiza un repositorio "
               "privado. Pídeselo a la persona, o hazlo tú en una Terminal.")
REFUSED = "No se analizó el repositorio privado: no se dio el consentimiento."
INSTALL_NOTICE = "\n".join((
    "Si instalas las dependencias, su código puede ejecutarse dentro de una máquina desechable.",
    "Los servidores externos pueden ver tu IP.",
    "Las consultas a OSV incluyen nombres y versiones de paquetes.",
    "Los registros de dominios reciben el dominio principal.",
    "La herramienta no envía credenciales en esas consultas.",
))

VIEWS = ("summary", "quiet", "verbose", "full", "json")
SEVERITIES = ("critical", "high", "medium", "low")


class Options(NamedTuple):
    url: str
    install: bool = False
    package_code: bool = False
    view: str = "summary"
    quiet: bool = False
    severity: Optional[str] = None
    no_color: bool = False
    no_icons: bool = False


def main(argv: Sequence[str], services: Services) -> int:
    """La orden completa. Devuelve el código de salida y deja el informe en la salida normal.

    `services` trae el motor, el reloj, la red, el puente con la máquina, el consentimiento y el
    progreso. La instalación y los motores reales se inyectan: aquí no se arranca nada.
    """
    listener = getattr(services, "listener", None) if isinstance(services, Services) else None
    try:
        try:
            return _main(argv, services)
        except KeyboardInterrupt:
            return EXIT_CANCELLED
    finally:
        if listener is not None:
            with contextlib.suppress(Exception):
                listener.close()


def _main(argv: Sequence[str], services: Services) -> int:
    if not isinstance(services, Services):
        return _refuse("No se pudo armar lo necesario para analizar el repositorio.")
    options = _parse(argv)
    if options is None:
        _err(USAGE)
        return EXIT_ERROR
    as_json = options.view == "json"
    progress = services.progress
    if hasattr(progress, "configure"):
        progress.configure(options, _colors(options.no_color))
    url_text, install, package_code = options.url, options.install, options.package_code
    try:
        address = understand(url_text)
    except Refused as error:
        return _refuse(str(error))
    if services.session.cancelled():
        return EXIT_CANCELLED
    if services.engine is None:
        return _refuse(NO_MOTOR)
    name = getattr(services.engine, "NAME", "")
    if type(name) is str and name and os.environ.get("MACGUARD_QUIET_ENGINE") != "1":
        _err(f"Usando {name}.")
    if install and os.environ.get("MACGUARD_QUIET_INSTALL_NOTICE") != "1":
        _err(INSTALL_NOTICE)
    consent = services.consent
    if _definitely_private(address):
        if not _has_terminal():
            return _refuse(NO_TERMINAL)
        if services.consent(address.ssh) is not True:
            return _refuse(REFUSED)
        consent = lambda url: True  # ya consintió para esta dirección exacta
    prepare = getattr(services.engine, "prepare", None)
    if callable(prepare):
        if prepare(_err) is not True:
            return _refuse("No se pudo preparar la imagen del sandbox. Comprueba que el motor funcione.")
    def ask(url):
        if isinstance(progress, _Progress):
            progress.finish()
        return consent(url)

    try:
        report = analyze(Request(address, install, package_code), services._replace(consent=ask))
    finally:
        if isinstance(progress, _Progress):
            progress.finish()
    if services.session.cancelled():
        return EXIT_CANCELLED
    conclusion = conclude(report.found, effective_missing(report))
    source = presentation.source_from_report(report, conclusion)
    model = presentation.build(source, options.severity)
    view = "summary" if options.view == "json" else options.view
    width = _width()
    save = as_json or os.environ.get("MACGUARD_SAVE_REPORT") == "1"
    if save:
        saved = presentation.render(model, view, width, stored_v1=True)
        payload = _report_json(report, model, conclusion, saved, package_code)
        _save_history(payload)
    if as_json:
        sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    else:
        text = presentation.render(model, view, width, _colors(options.no_color), not options.no_icons)
        sys.stdout.write(text + "\n")
    return CONCLUSION_CODES[conclusion]


DOMAIN = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+")


def _public_domain(one) -> str:
    """El dominio público de un hallazgo de dominio, para URLVoid. Vacío si no es un dominio o es una IP."""
    if not one.code.startswith("domain"):
        return ""
    text = one.what.replace("[.]", ".").lower()
    if re.fullmatch(r"[0-9.]+", text) or len(text) > 253:
        return ""
    return text if DOMAIN.fullmatch(text) else ""


def _report_json(report, model: dict, conclusion: str, text: str, package_code: bool = False) -> dict:
    """El informe estructurado que leen la ventana y el historial."""
    now = datetime.now().astimezone()
    payload = dict(model)
    payload.update({
        "v": 1,
        "id": now.strftime("%Y%m%dT%H%M%S") + "-" + os.urandom(4).hex(),
        "checked": now.isoformat(timespec="seconds"),
        "address": report.address,
        "branch": report.branch,
        "commit": report.commit,
        "conclusion": conclusion,
        "phases": {name: bool(value) for name, value in report.phases.items()},
        "missing": list(report.missing),
        "unchecked": list(report.unchecked),
        "installed": bool(report.installed),
        "package_code": bool(package_code),
        "text": text,
    })
    return payload


HISTORY_NAME = "repositories.json"


def _history_folder() -> str:
    return os.path.join(os.path.expanduser("~"), "Library", "Application Support", "MacCodeGuard")


def _save_history(payload: dict) -> None:
    """Guarda el último informe en la carpeta de datos, sin el código. Si no se puede, no cambia nada."""
    try:
        from store import Store
        folder = _history_folder()
        if not os.path.isdir(folder):
            os.makedirs(folder, mode=0o700, exist_ok=True)
        store = Store(folder)
        reports = []
        raw = store.read(HISTORY_NAME, 8_000_000)
        if raw:
            try:
                value = json.loads(raw)
            except ValueError:
                value = None
            if (type(value) is dict and value.get("v") == 1 and type(value.get("reports")) is list):
                reports = [one for one in value["reports"] if type(one) is dict][:50]
        reports = [payload] + reports
        store.write(HISTORY_NAME, json.dumps({"v": 1, "reports": reports[:50]}, ensure_ascii=False))
    except Exception:
        pass


def _parse(argv: Sequence[str]) -> Optional[Options]:
    """Las opciones del análisis, o None si están mal escritas o hay modos incompatibles."""
    url = ""
    install = package_code = no_color = no_icons = False
    severity = None
    modes = []
    quiet = False
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "--install":
            if install:
                return None
            install = True
        elif arg == "--review-package-code":
            if package_code:
                return None
            package_code = True
        elif arg == "--no-color":
            if no_color:
                return None
            no_color = True
        elif arg == "--no-icons":
            if no_icons:
                return None
            no_icons = True
        elif arg in ("--summary", "--quiet", "--verbose", "--full", "--json"):
            mode = arg[2:]
            if mode in modes:
                return None
            modes.append(mode)
            if mode == "quiet":
                quiet = True
        elif arg == "--severity":
            index += 1
            if index >= len(argv) or argv[index] not in SEVERITIES or severity is not None:
                return None
            severity = argv[index]
        elif arg.startswith("-") or arg == "":
            return None
        elif url:
            return None
        else:
            url = arg
        index += 1
    if not url:
        return None
    if "json" in modes:
        if any(mode not in ("json", "quiet") for mode in modes):
            return None
        view = "json"
    elif quiet:
        if any(mode != "quiet" for mode in modes):
            return None
        view = "quiet"
    else:
        detail = [mode for mode in modes if mode in ("summary", "verbose", "full")]
        if len(detail) > 1:
            return None
        view = detail[0] if detail else "summary"
    return Options(url, install, package_code, view, quiet, severity, no_color, no_icons)


def _options(argv: Sequence[str]) -> Tuple[Optional[str], bool, bool]:
    """(URL, instalar, revisar código de paquetes) o (None, False, False) si está mal escrito."""
    options = _parse(argv)
    if options is None:
        return None, False, False
    return options.url, options.install, options.package_code


def _definitely_private(address: Address) -> bool:
    """Un repositorio que se sabe privado antes de empezar: por ssh a un servidor que no es uno de
    los tres que se intentan primero por https. Los demás pueden serlo, y se descubren al descargar."""
    return address.is_ssh and address.host not in SITES


def _colors(no_color: bool = False) -> bool:
    """Colores solo en una Terminal y sin NO_COLOR. Sin ellos, el informe dice lo mismo letra por letra."""
    return not no_color and "NO_COLOR" not in os.environ and sys.stdout.isatty()


def _width() -> int:
    columns = shutil.get_terminal_size((80, 24)).columns
    return max(40, min(columns, 120))


def _has_terminal() -> bool:
    """Si hay una Terminal donde responder. En una prueba o con un agente, no."""
    return sys.stdin is not None and sys.stdin.isatty()


def _refuse(text: str) -> int:
    _err(text)
    return EXIT_ERROR


def _err(text: str) -> None:
    sys.stderr.write(text + "\n")
    sys.stderr.flush()


# --- Los servicios reales, para cuando se corra instalado ---


class _Clock:
    def today(self) -> date:
        return date.today()


def _resolve(name: str) -> Tuple[str, ...]:
    try:
        infos = socket.getaddrinfo(name, 443, proto=socket.IPPROTO_TCP)
    except OSError:
        return ()
    return tuple(dict.fromkeys(info[4][0] for info in infos))


def _connect(ip: str, port: int):
    return socket.create_connection((ip, port)).close


def _stop() -> None:
    return None


def _consent_ask(url: str) -> bool:
    """Pregunta por un repositorio privado, antes de descargarlo. Sin una Terminal, False."""
    if not _has_terminal():
        return False
    _err("Es un repositorio privado: para leerlo, mac-code-guard lo descargará en esta Mac con tus "
         "credenciales, sin dejar copia de los archivos, y los borrará al terminar. No se envían "
         "credenciales a nadie.")
    sys.stderr.write("¿Analizar este repositorio privado? [s/N] ")
    sys.stderr.flush()
    answer = sys.stdin.readline()
    return answer.strip().lower() in ("s", "sí", "si")


PHASE_INFO = {
    "comprobación": ("🔎", "Verificando requisitos del entorno aislado"),
    "descarga": ("📥", "Descargando el código para analizarlo"),
    "lectura": ("📄", "Leyendo archivos de configuración y scripts"),
    "paquetes": ("📦", "Revisando dependencias y consultando OSV"),
    "instalación": ("⚙️", "Preparando la instalación en el sandbox"),
    "limpieza": ("🧹", "Liberando recursos temporales del análisis"),
}


def _fold(text: str) -> str:
    if text.isascii():
        return text
    return "".join(one for one in unicodedata.normalize("NFKD", text) if not unicodedata.combining(one))


class _Progress:
    """El avance, por la salida de errores para no mezclarse con el informe."""

    def __init__(self):
        self.view = "summary"
        self.quiet = False
        self.colors = False
        self.icons = True
        self.active = False

    def configure(self, options: Options, colors: bool) -> None:
        self.view = options.view
        self.quiet = options.quiet or options.view == "quiet"
        self.icons = not options.no_icons and options.view != "json"
        self.colors = bool(colors and options.view != "json")

    def _unicode(self) -> bool:
        stream = sys.stderr
        encoding = str(getattr(stream, "encoding", "") or "").lower()
        tty = getattr(stream, "isatty", lambda: False)()
        return "utf" in encoding and bool(tty)

    def finish(self) -> None:
        if self.active:
            sys.stderr.write("\n")
            sys.stderr.flush()
            self.active = False

    def _write(self, line: str) -> None:
        self.finish()
        sys.stderr.write(line + "\n")
        sys.stderr.flush()

    def phase(self, name: str) -> None:
        if self.quiet:
            return
        unicode = self._unicode()
        icon, desc = PHASE_INFO.get(name, ("", name))
        if unicode and self.view != "json" and name in PHASE_INFO:
            # La barra indica la etapa, no una estimación del tiempo restante.
            total = len(PHASE_INFO)
            step = tuple(PHASE_INFO).index(name) + 1
            bar = "━" * step + "─" * (total - step)
            prefix = f"{bar}  {step} de {total} · "
            try:
                columns = min(120, os.get_terminal_size(sys.stderr.fileno()).columns) - 1
            except (AttributeError, OSError, ValueError):
                columns = 79
            if len(prefix + desc) > columns:
                desc = name.capitalize()
            if len(prefix + desc) > columns:
                self._write(f"{step}/{total} {desc}")
                return
            if columns >= len(prefix + desc) + 9:
                prefix = "Sandbox  " + prefix
            line = presentation._paint(prefix, "36;1", self.colors) + desc
            sys.stderr.write("\r" + line + " " * max(0, columns - len(prefix + desc)))
            sys.stderr.flush()
            self.active = True
            return
        shown_name = name if unicode else _fold(name)
        shown_desc = desc if unicode else _fold(desc)
        ellipsis = "…" if unicode else "..."
        if self.icons and unicode:
            self._write(f"mac-code-guard: {shown_name}{ellipsis}  {icon} {shown_desc}")
        else:
            self._write(f"mac-code-guard: {shown_name}{ellipsis} {shown_desc}")

    def omitted(self, name: str, text: str) -> None:
        if self.quiet:
            return
        unicode = self._unicode()
        icon, _ = PHASE_INFO.get(name, ("", name))
        shown_name = name if unicode else _fold(name)
        shown_text = text if unicode else _fold(text)
        ellipsis = "…" if unicode else "..."
        if self.icons and unicode:
            self._write(f"mac-code-guard: {shown_name}{ellipsis}  {icon} [OMITIDA] {shown_text}")
        else:
            self._write(f"mac-code-guard: {shown_name}{ellipsis} [OMITIDA] {shown_text}")

    def failed(self, name: str, text: str) -> None:
        unicode = self._unicode()
        shown = text if unicode else _fold(text)
        if name == "instalación":
            if "tráfico del sandbox" in text:
                shown = "Sin acceso a Internet. No se instalaron las dependencias."
            elif "agotó el tiempo" in text:
                shown = "Se agotó el tiempo. No se instalaron las dependencias."
            elif "límite de datos" in text:
                shown = "Se agotó el límite de datos. No se instalaron las dependencias."
            elif "se canceló el análisis" in text:
                shown = "Se canceló el análisis. No se instalaron las dependencias."
        self._write(f"  [ERROR] {shown}")


class _Bridge:
    """Lo que el análisis pide antes de crear la máquina: la imagen y la señal de cancelación."""

    image = Image("arm64", "0.0.0", "0" * 64)

    def cancelled(self) -> bool:
        return False


class _Listener:
    """El proxy que escucha en la Mac: el único destino que el cortafuegos de la VM deja pasar.

    Escucha desde antes de crear la máquina, porque el cortafuegos necesita su puerto; el Gateway
    de cada análisis se ata cuando ya existe.
    """

    def __init__(self):
        self.pins = {}
        self._outbound = proxy_server.Outbound()
        self._server = proxy_server.Server(outbound=self._outbound)
        self._server.start()
        self.port = self._server.port
        self._closed = False

    def attach(self, gateway, peer):
        self._server.attach(gateway, peer)

    def close(self):
        if not self._closed:
            self._closed = True
            self._server.close()

    def resolve(self, name):
        if name in self.pins:
            return (self.pins[name],)
        return _resolve(name)

    def connect(self, ip, port):
        return self._outbound.connect(ip, port)


def _select_engine(port: int, pins):
    """Apple container y, si no está o no sirve, Colima. La imagen se prepara después, cuando ya se
    sabe que hay algo que analizar."""
    if os.environ.get("MACGUARD_TEST_ROOT"):
        return None  # las pruebas de la Terminal no arrancan motores
    reference = os.environ.get("MACGUARD_SANDBOX_IMAGE") or apple_container.image_reference()
    root = os.path.join(tempfile.gettempdir(), RESERVE_DIR)
    try:
        import sandbox_info
        preference = sandbox_info.preference()
    except Exception:
        preference = ""
    order = ([preference] if preference in ("appleContainer", "colima") else []) + [
        name for name in ("appleContainer", "colima") if name != preference]
    for name in order:
        if name == "appleContainer":
            engine = apple_container.AppleContainer(
                apple_container.CLI(reference, proxy_port=port, pins=pins), os.path.join(root, "machines"))
        else:
            engine = colima.Colima(
                colima.CLI(reference, proxy_port=port, pins=pins), os.path.join(root, "colima-machines"))
        try:
            engine.probe()
            return engine
        except Unusable:
            pass
    return None


def build_services() -> Services:
    """Los servicios reales: el proxy que escucha, el motor si está, y el reloj, la red y el progreso."""
    listener = _Listener()
    network = proxy.Network(listener.resolve, listener.connect, listener.close)
    engine = _select_engine(listener.port, listener.pins)
    return Services(
        engine=engine,
        clock=_Clock(),
        network=network,
        session=_Bridge(),
        consent=_consent_ask,
        progress=_Progress(),
        listener=listener,
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], build_services()))
