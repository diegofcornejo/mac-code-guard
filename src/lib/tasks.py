"""Tareas de VS Code (y Cursor, Windsurf o VSCodium) que corren solas al abrir una carpeta.

Así entra el malware que llega en ofertas de trabajo falsas: un repositorio con una de esas tareas, que lo descarga.
Los archivos vienen de repositorios ajenos, así que solo se comparan: en los hallazgos va una
huella del contenido y nunca el contenido.

Uso: tasks.py HOME   (escribe los hallazgos de la sección 11 para read_findings)
"""
import errno
import hashlib
import os
import re
import signal
import stat
import sys
from typing import Iterator, Tuple

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))  # con -I, Python no busca en la carpeta del programa

from advice import ALERT_STEPS, FIND_OUT  # noqa: E402

MAX_BYTES = 2_000_000
MAX_DEPTH = 7
MAX_SECONDS = 30  # 30.000 carpetas tardan menos de uno
SKIP = {
    "node_modules", "Library", "Applications", "Music", "Movies", "Pictures", "vendor", "dist", "build",
    "Pods", "DerivedData", "venv", "__pycache__", "target",
}
EDITORS = ("Code", "Code - Insiders", "Cursor", "Windsurf", "VSCodium")

DANGEROUS = re.compile(
    r"\bcurl\b|\bwget\b|https?://|\bnode\s+-e\b|\beval\b|base64|python3?\s+-c|\|\s*(?:ba|z)?sh\b|vercel\.app|short\.gy"
    r"|(?P<hidden>\S[ \t]{150,}\S)", re.I)
# El comentario con el que VS Code crea cada tasks.json: sin quitarlo, todos parecerían descargar algo.
TEMPLATE_LINK = re.compile(r"https://go\.microsoft\.com/fwlink/\?LinkId=733558(?!\w)", re.I)
# Una dirección de esta misma Mac, que es normal abrir al empezar a trabajar. Tiene que seguir una
# «/» o el final del texto: en «localhost.x.com», «localhost@x.com» y hasta «localhost @x.com» manda x.com.
LOCAL_ADDRESS = re.compile(r"""https?://(?:localhost|127\.0\.0\.1)(?::[0-9]+)?(?=/|(?:\\"|')?")""", re.I)
AUTOMATIC_TASKS = re.compile(r'"task\.allowAutomaticTasks"\s*:\s*"on"')


def read(path: str) -> Tuple[bytes, bool]:
    """El comienzo del archivo y si eso es todo. Vacío si no existe; OSError si no se puede leer."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)  # sin NONBLOCK, un FIFO espera para siempre
    except (FileNotFoundError, NotADirectoryError):
        return b"", True
    with open(fd, "rb") as file:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(errno.EINVAL, "no es un archivo normal", path)
        content = file.read(MAX_BYTES + 1)
    return content, len(content) <= MAX_BYTES


def as_json_text(text: str) -> str:
    """El texto con los \\uXXXX resueltos: «"run\\u004fn"» también es «"runOn"»."""
    return re.sub(r"\\u([0-9a-f]{4})", lambda match: chr(int(match[1], 16)), text, flags=re.I)


def is_workspace(name: str) -> bool:
    """El archivo de un área de trabajo puede tener las mismas tareas que un tasks.json."""
    return name.casefold().endswith(".code-workspace")


def is_foreign(path: str) -> bool:
    """Si es de otro usuario. Si no se puede preguntar, vale el dueño de la carpeta que lo tiene."""
    while True:
        try:
            return os.stat(path).st_uid != os.getuid()
        except PermissionError:
            path = os.path.dirname(path)
        except OSError:
            return False


class Report:
    def __init__(self, home: str) -> None:
        self.home = home

    def show(self, path: str) -> str:
        shown = "~" + path[len(self.home):] if path.startswith(self.home + "/") else path
        return shown.replace("\n", "\\n")

    def add(self, level: str, code: str, subject: str, title: str = "", detail: str = "", action: str = "") -> None:
        fields = (level, "11", code, subject, title, detail, action)
        sys.stdout.buffer.write("".join(field + "\0" for field in fields).encode("utf-8", "surrogateescape"))
        sys.stdout.buffer.flush()  # de una vez: si no termina, esto no se pierde

    def blocked(self, path: str) -> None:
        self.add("aviso", "blocked", self.show(path))  # read_findings pone los textos

    def read(self, path: str) -> Tuple[bytes, bool]:
        try:
            return read(path)
        except OSError:
            return b"", False

    def check_tasks(self, path: str) -> None:
        content, whole = self.read(path)
        raw = content.decode("utf-8", "replace")
        text = as_json_text(raw)
        automatic = '"runOn"' in text and '"folderOpen"' in text
        # Antes de resolver los \uXXXX: así una comilla sin «\» siempre es el final de un texto.
        suspicious = as_json_text(LOCAL_ADDRESS.sub(" ", TEMPLATE_LINK.sub(" ", raw)))
        match = DANGEROUS.search(suspicious) if automatic else None
        if not whole and not match:  # el relleno no esconde lo que sí se alcanzó a leer
            self.blocked(path)
            return
        if not automatic:
            return
        shown = self.show(path)
        runs = f"{shown} corre en cuanto abres {'ese archivo' if is_workspace(path) else 'la carpeta'} en el editor"
        # Con la huella, si cambia lo que corre vuelve a avisar aunque ya se haya revisado.
        fingerprint = f"Huella del contenido: {hashlib.sha256(content).hexdigest()[:12]}."
        if match:
            sign = "código escondido tras muchos espacios" if match["hidden"] else f"«{match[0][:30]}»"
            self.add(
                "alerta", "autorun_task_malicious", shown,
                "Una tarea que corre sola al abrir una carpeta descarga o esconde código",
                f"{runs}, y contiene {sign}. Un repositorio malicioso puede instalar así su malware. {fingerprint}",
                f"No abras esa carpeta en el editor. Si ya la abriste, {ALERT_STEPS}",
            )
        else:
            self.add(
                "aviso", "autorun_task", shown,
                "Una tarea corre sola al abrir una carpeta en el editor",
                f"{runs}. {fingerprint}",
                "Mira qué ejecuta. Si es de tu proyecto y la reconoces, márcala como revisada. "
                f"Si no, no abras esa carpeta en el editor y no la borres: {FIND_OUT}",
            )

    def check_settings(self, path: str) -> None:
        content, whole = self.read(path)
        if not AUTOMATIC_TASKS.search(as_json_text(content.decode("utf-8", "replace"))):
            if not whole:
                self.blocked(path)
            return
        shown = self.show(path)
        self.add(
            "aviso", "auto_tasks_enabled", shown,
            "Tu editor corre las tareas de los repositorios sin preguntar",
            f"{shown} tiene \"task.allowAutomaticTasks\": \"on\".",
            "Cambia ese valor a \"off\" en la configuración del editor, para que pregunte antes de correrlas.",
        )

    def on_walk_error(self, error: OSError) -> None:
        if error.errno in (errno.ENOENT, errno.ENOTDIR):  # la borraron mientras tanto
            return
        # Dentro de un proyecto es normal que haya carpetas de otro usuario, como los datos de
        # Docker, y si la persona no puede leerlas, su editor tampoco. Una suya sí se informa: la
        # pudo cerrar cualquier programa, y eso no puede cerrar una alerta. macOS niega con EPERM.
        inside_project = os.path.dirname(error.filename) not in (self.home, os.path.dirname(self.home))
        if error.errno == errno.EACCES and inside_project and is_foreign(error.filename):
            return
        self.blocked(error.filename)

    def task_files(self) -> Iterator[str]:
        base_depth = self.home.count("/")
        for folder, subfolders, files in os.walk(self.home, onerror=self.on_walk_error):
            # Un enlace a una carpeta cerrada aparece entre los archivos.
            for name in subfolders + files:
                if name.casefold() == ".vscode":  # el disco no distingue mayúsculas, ni «ſ» de «s»
                    yield os.path.join(folder, name, "tasks.json")
            yield from (os.path.join(folder, name) for name in files if is_workspace(name))
            too_deep = folder.count("/") - base_depth >= MAX_DEPTH
            subfolders[:] = [] if too_deep else [
                name for name in subfolders if not name.startswith(".") and name not in SKIP
            ]


def main(home: str) -> None:
    report = Report(home.rstrip("/"))
    for path in report.task_files():
        report.check_tasks(path)
    for editor in EDITORS:
        user = os.path.join(report.home, "Library/Application Support", editor, "User")
        report.check_tasks(os.path.join(user, "tasks.json"))
        report.check_settings(os.path.join(user, "settings.json"))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Uso: tasks.py HOME")
    signal.alarm(MAX_SECONDS)  # lo corta el sistema: Python no puede hacerlo mientras espera un disco
    main(sys.argv[1])
