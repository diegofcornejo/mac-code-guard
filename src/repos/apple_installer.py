"""Descarga y abre el instalador oficial de Apple container, comprobado por su huella y su firma.

Uso: apple_installer.py install  (un JSON en la salida normal; el avance va por la salida de errores)

Versión fijada: 1.8.0. La huella es la del archivo container-1.8.0-installer-signed.pkg publicado por Apple, y la
firma tiene que ser del equipo de Apple «Containerization» (UPBK2H6LZM), aceptada por macOS.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

HERE = os.path.dirname(os.path.realpath(__file__))
SRC = os.path.dirname(HERE)
sys.path[:0] = [HERE]

VERSION = "1.8.0"
URL = "https://github.com/apple/container/releases/download/1.8.0/container-1.8.0-installer-signed.pkg"
SHA256 = "bfa054108ad09e93d338d5a1c3e78eb36b7520893e38650aad47ffefa984fe45"
TEAM = "Developer ID Installer: Apple Inc. - Containerization (UPBK2H6LZM)"
LIMIT = 400_000_000


def fetch(url, path, say):
    request = urllib.request.Request(url, headers={"User-Agent": "mac-code-guard"})
    done = 0
    next_report = 0
    with urllib.request.urlopen(request, timeout=60) as response, open(path, "wb") as stream:
        total = int(response.headers.get("Content-Length") or 0)
        if total > LIMIT:
            raise ValueError
        while True:
            chunk = response.read(1 << 20)
            if not chunk:
                break
            done += len(chunk)
            if done > LIMIT:
                raise ValueError
            stream.write(chunk)
            if done >= next_report:
                next_report = done + (8 << 20)
                megabytes = done / 1_000_000
                say("Descargando Apple container… %.0f MB%s" % (
                    megabytes, " de %.0f" % (total / 1_000_000) if total else ""))


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def signature_ok(path):
    try:
        done = subprocess.run(["/usr/sbin/pkgutil", "--check-signature", path],
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              timeout=60)
    except (OSError, subprocess.SubprocessError):
        return False
    text = done.stdout.decode("utf-8", "replace")
    return (done.returncode == 0
            and "signed by a developer certificate issued by Apple for distribution" in text
            and "trusted by the Apple notary service" in text
            and TEAM in text)


def installed():
    import apple_container
    cli = apple_container.CLI(apple_container.image_reference())
    version = cli.version()
    comparable = apple_container._comparable(version)
    return bool(comparable is not None and comparable >= apple_container._comparable(apple_container.MIN_VERSION))


def main(argv):
    say = lambda text: print(text, file=sys.stderr, flush=True)
    if argv != ["install"]:
        sys.stdout.write(json.dumps({"ok": False, "message": "Uso: apple_installer.py install"}) + "\n")
        return 2
    if os.environ.get("MACGUARD_TEST_ROOT"):
        sys.stdout.write(json.dumps({"ok": False, "message": "La app de prueba no instala nada."}) + "\n")
        return 1
    if installed():
        state = prepare_image(say)
        state["message"] = "Apple container ya está instalado."
        sys.stdout.write(json.dumps(state) + "\n")
        return 0 if state.get("ok") else 1
    folder = tempfile.mkdtemp(prefix="mcg-installer-")
    path = os.path.join(folder, "container-installer.pkg")
    try:
        try:
            say("Descargando Apple container %s…" % VERSION)
            fetch(URL, path, say)
        except Exception:
            sys.stdout.write(json.dumps({"ok": False, "message": "No se pudo descargar Apple container."}) + "\n")
            return 1
        if not os.path.isfile(path) or sha256(path) != SHA256:
            sys.stdout.write(json.dumps({"ok": False,
                                         "message": "El archivo descargado no es el de Apple container fijado."}) + "\n")
            return 1
        if not signature_ok(path):
            sys.stdout.write(json.dumps({"ok": False,
                                         "message": "El instalador no tiene la firma de Apple esperada."}) + "\n")
            return 1
        say("Abriendo el instalador. macOS te pedirá la contraseña.")
        try:
            subprocess.run(["/usr/bin/open", "-W", path], stdin=subprocess.DEVNULL, timeout=3600)
        except (OSError, subprocess.SubprocessError):
            pass
        if not installed():
            sys.stdout.write(json.dumps({"ok": False, "message": "Apple container no quedó instalado."}) + "\n")
            return 1
        state = prepare_image(say)
        state["message"] = "Apple container quedó instalado y la imagen del sandbox está lista."
        sys.stdout.write(json.dumps(state) + "\n")
        return 0 if state.get("ok") else 1
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def prepare_image(say):
    import apple_container
    cli = apple_container.CLI(apple_container.image_reference())
    registry = os.path.join(os.environ.get("TMPDIR", "/tmp"), "mac-code-guard-sandbox", "machines")
    engine = apple_container.AppleContainer(cli, registry)
    try:
        ok = engine.prepare(say) is True
    except Exception:
        ok = False
    if ok:
        sys.path.insert(0, HERE)
        import sandbox_info
        result = sandbox_info.state()
        result["ok"] = True
        return result
    return {"ok": False, "message": "No se pudo preparar la imagen del sandbox."}


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
