"""La entrada de Terminal para analizar un repositorio, sin la lanzadora ni permisos.

`mac-code-guard --analyze-repo URL [--install]` analiza una dirección antes de clonarla, dentro de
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
import os
import socket
import sys
from datetime import date
from typing import Optional, Sequence, Tuple

HERE = os.path.dirname(os.path.realpath(__file__))
SRC = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(SRC, "lib"), os.path.join(SRC, "npm-guard")]

import proxy
from address import Address, Refused, SITES, understand
from analysis import Request, Services, analyze
from findings import conclude
from image import Image
from protocol import effective_missing, report_text

EXIT_NOTHING = 0
EXIT_REVIEW = 1
EXIT_DO_NOT_CLONE = 2
EXIT_ERROR = 3
EXIT_CANCELLED = 130

CONCLUSION_CODES = {"nothing": EXIT_NOTHING, "review": EXIT_REVIEW, "no": EXIT_DO_NOT_CLONE}

USAGE = "Uso: mac-code-guard --analyze-repo URL [--install]. URL es la página principal de un repositorio."
NO_MOTOR = ("No hay un motor para analizar repositorios. Instala Apple container: es gratis, necesita un chip "
            "de Apple y macOS 26 o posterior, y macOS te pedirá la contraseña. También sirven Colima, Docker "
            "Sandboxes, Docker Desktop u OrbStack, si ya los tienes. Mientras tanto, el resto de mac-code-guard "
            "sigue igual.")
NO_TERMINAL = ("No hay una Terminal donde responder, y sin consentir no se analiza un repositorio "
               "privado. Pídeselo a la persona, o hazlo tú en una Terminal.")
REFUSED = "No se analizó el repositorio privado: no se dio el consentimiento."
INSTALL_NOTICE = ("Si instalas las dependencias, su código se ejecuta dentro de una máquina desechable "
                  "y sale a internet por tu conexión: el servidor ve tu dirección. Se envían a OSV "
                  "los nombres y versiones de los paquetes y, a los registros de dominios, el dominio "
                  "principal. No se envían credenciales.")


def main(argv: Sequence[str], services: Services) -> int:
    """La orden completa. Devuelve el código de salida y deja el informe en la salida normal.

    `services` trae el motor, el reloj, la red, el puente con la máquina, el consentimiento y el
    progreso. La instalación y los motores reales se inyectan: aquí no se arranca nada.
    """
    if not isinstance(services, Services):
        return _refuse("No se pudo armar lo necesario para analizar el repositorio.")
    url_text, install = _options(argv)
    if url_text is None:
        _err(USAGE)
        return EXIT_ERROR
    try:
        address = understand(url_text)
    except Refused as error:
        return _refuse(str(error))
    if services.session.cancelled():
        return EXIT_CANCELLED
    if services.engine is None:
        return _refuse(NO_MOTOR)
    if install:
        _err(INSTALL_NOTICE)
    consent = services.consent
    if _definitely_private(address):
        if not _has_terminal():
            return _refuse(NO_TERMINAL)
        if services.consent(address.ssh) is not True:
            return _refuse(REFUSED)
        consent = lambda url: True  # ya consintió para esta dirección exacta
    report = analyze(Request(address, install), services._replace(consent=consent))
    if services.session.cancelled():
        return EXIT_CANCELLED
    sys.stdout.write(report_text(report, _colors()) + "\n")
    # La salida sale de la MISMA conclusión que muestra el informe: el `missing` efectivo (commit,
    # cobertura y fases) ya lo calcula `report_text`.
    return CONCLUSION_CODES[conclude(report.found, effective_missing(report))]


def _options(argv: Sequence[str]) -> Tuple[Optional[str], bool]:
    """(URL, instalar) o (None, False) si está mal escrito. Nunca se evalúa la dirección."""
    if len(argv) == 1 and argv[0] != "--install":
        return argv[0], False
    if len(argv) == 2 and argv[1] == "--install" and argv[0] != "--install":
        return argv[0], True
    return None, False


def _definitely_private(address: Address) -> bool:
    """Un repositorio que se sabe privado antes de empezar: por ssh a un servidor que no es uno de
    los tres que se intentan primero por https. Los demás pueden serlo, y se descubren al descargar."""
    return address.is_ssh and address.host not in SITES


def _colors() -> bool:
    """Colores solo en una Terminal y sin NO_COLOR. Sin ellos, el informe dice lo mismo letra por letra."""
    return "NO_COLOR" not in os.environ and sys.stdout.isatty()


def _has_terminal() -> bool:
    """Si hay una Terminal donde responder. En una prueba o con un agente, no."""
    return sys.stdin is not None and sys.stdin.isatty()


def _refuse(text: str) -> int:
    _err(text)
    return EXIT_ERROR


def _err(text: str) -> None:
    sys.stderr.write(text + "\n")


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


class _Progress:
    """El avance, por la salida de errores para no mezclarse con el informe."""

    def phase(self, name: str) -> None:
        _err(f"mac-code-guard: {name}…")


class _Bridge:
    """El puente con la máquina. Sin motor no se usa; sus métodos quedan inertes hasta que una
    versión próxima conecte Colima y traiga los datos por el canal de control ya validado."""

    image = Image("arm64", "0.0.0", "0" * 64)

    def cancelled(self) -> bool:
        return False


def build_services() -> Services:
    """Los servicios reales. El motor es None: la próxima versión conecta Colima con su backend
    real; mientras tanto, el análisis dice cómo descargarlo y el resto del guard sigue igual."""
    return Services(
        engine=None,
        clock=_Clock(),
        network=proxy.Network(_resolve, _connect, _stop),
        session=_Bridge(),
        consent=_consent_ask,
        progress=_Progress(),
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], build_services()))
