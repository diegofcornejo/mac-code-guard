"""Baja una respuesta de internet, con límites de tamaño y de tiempo.

Lo que llega lo escribió otra persona, quizás para engañar. Nada de aquí lo interpreta: solo se limita cuánto se recibe y cuánto
se espera. Lo usan npm-guard y la revisión de los dominios de un repositorio.
"""
import contextlib
import gzip
import json
import queue
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit


class NotFound(Exception):
    pass


class TooBig(Exception):
    """Más de lo que se acepta: bytes, versiones o tiempo para leerlo."""


class SameServer(urllib.request.HTTPRedirectHandler):
    """Sigue una redirección solo si es al mismo servidor. Las demás terminan como un error."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(newurl)[:2] != urlsplit(req.full_url)[:2]:
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def next_of(answers, seconds=float("inf")):
    """La próxima respuesta, o TimeoutError si tarda más de `seconds`. Espera de a ratos: Python no ve una señal que llega justo
    antes de esperar, y ese Ctrl-C se perdería hasta que llegara algo.

    `get_nowait` no sobra: en Python 3.9, `get` puede no terminar nunca si el tiempo se acaba apenas empieza, salvo que la cola
    ya se haya visto vacía."""
    deadline = time.monotonic() + seconds
    while True:
        with contextlib.suppress(queue.Empty):
            return answers.get_nowait()
        left = deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError()
        with contextlib.suppress(queue.Empty):
            return answers.get(timeout=min(0.5, left))


def within(seconds, work):
    """Lo que devuelve `work`, o TimeoutError si tarda más. El límite de urllib es para cada lectura, y no para todas.

    El trabajo que no terminó se abandona: su hilo es daemon, así que no detiene la salida del programa.
    """
    answers = queue.SimpleQueue()

    def run():
        try:
            answers.put((work(), None))
        except Exception as e:  # noqa: BLE001
            answers.put((None, e))

    threading.Thread(target=run, name="npm-guard", daemon=True).start()
    result, error = next_of(answers, seconds)
    if error:
        raise error
    return result


def download(url, body, timeout, limit, accept="*/*", same_server=False):
    """Los bytes de una respuesta, ya descomprimidos. `timeout` es para toda la respuesta. Con `same_server`, una redirección a
    otro servidor es un error."""
    headers = {"Accept-Encoding": "gzip", "User-Agent": "npm-guard", "Accept": accept}
    if body is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(body).encode()
    request = urllib.request.Request(url, data=body, headers=headers)
    open_url = urllib.request.build_opener(SameServer).open if same_server else urllib.request.urlopen
    deadline = time.monotonic() + timeout

    def read():
        raw = bytearray()
        try:
            with open_url(request, timeout=timeout) as r:
                stream = gzip.GzipFile(fileobj=r) if r.headers.get("Content-Encoding") == "gzip" else r
                while time.monotonic() < deadline:  # si ya se abandonó, que no siga ocupando memoria
                    piece = stream.read(65536)
                    if not piece:
                        if r.length:  # http.client no avisa que faltó una parte
                            raise EOFError()
                        return raw
                    raw += piece
                    if len(raw) > limit:
                        raw.clear()  # el error guarda las variables de esta función
                        raise TooBig()
        except urllib.error.HTTPError as e:
            e.close()  # tiene adentro la conexión, que seguiría abierta mientras alguien guarde el error
            if e.code == 404:
                raise NotFound() from e
            raise
        raise TimeoutError()

    return within(timeout, read)
