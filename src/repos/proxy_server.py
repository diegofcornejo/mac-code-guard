"""El proxy que escucha en la Mac: atiende a la VM y pasa cada pedido por el Gateway.

Solo entiende CONNECT, que es lo que usa git para https. La conexión al destino la hace
`connect` (el de `Network`), que además deja el socket en `Outbound` para este bucle. Cada
bloque que se reenvía se descuenta en `Gateway.transfer` antes de mandarlo.
"""
import select
import socket
import threading

MAX_HEAD = 16 * 1024  # bytes del pedido; más que esto es un cliente roto
TIMEOUT = 10.0
BLOCK = 65536
MAX_CLIENTS = 64     # conexiones a la vez; más que esto no puede atender ni interesa


class Outbound:
    """El `connect` real de `Network`: conecta y deja el socket para el proxy que atiende."""

    def __init__(self):
        self.last = None

    def connect(self, ip, port):
        sock = socket.create_connection((ip, port), timeout=TIMEOUT)
        self.last = sock
        return sock.close


class Server:
    """Atiende las conexiones de la VM, cada una en su hilo, con el Gateway como única política.

    El puerto se escucha desde antes de crear la máquina; el Gateway de cada análisis se ata
    con `attach` cuando ya existe. Sin Gateway, cualquier conexión recibe 403. Una conexión
    keep-alive no puede dejar esperando a las demás.
    """

    def __init__(self, gateway=None, peer=None, outbound=None, host="0.0.0.0"):
        self._gateway = gateway
        self._peer = peer
        self._outbound = outbound if outbound is not None else Outbound()
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind((host, 0))
        self._sock.listen(8)
        self.port = self._sock.getsockname()[1]
        self._stop = False
        self._thread = None
        self._slots = threading.BoundedSemaphore(MAX_CLIENTS)

    def attach(self, gateway, peer):
        if self._gateway is not None or self._peer is not None:
            raise ValueError("el proxy ya tiene un gateway")
        self._gateway = gateway
        self._peer = peer

    def start(self):
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def close(self):
        self._stop = True
        try:
            self._sock.close()
        except OSError:
            pass

    def _serve(self):
        while not self._stop:
            try:
                conn, _ = self._sock.accept()
            except OSError:
                return
            if not self._slots.acquire(blocking=False):
                try:
                    conn.close()
                except OSError:
                    pass
                continue
            threading.Thread(target=self._client, args=(conn,), daemon=True).start()

    def _client(self, conn):
        try:
            self._one(conn)
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass
            self._slots.release()

    def _one(self, conn):
        conn.settimeout(TIMEOUT)
        head = b""
        while b"\r\n\r\n" not in head and len(head) <= MAX_HEAD:
            chunk = conn.recv(4096)
            if not chunk:
                return
            head += chunk
        lines = head.split(b"\r\n")
        parts = lines[0].decode("latin-1").split(" ")
        if len(parts) != 3 or parts[0] != "CONNECT":
            conn.sendall(b"HTTP/1.1 405 Method Not Allowed\r\n\r\n")
            return
        authority = parts[1]
        host = ""
        for header in lines[1:]:
            name, _, value = header.partition(b":")
            if name.strip().lower() == b"host":
                host = value.strip().decode("latin-1")
        if self._gateway is None or self._peer is None:
            conn.sendall(b"HTTP/1.1 403 Forbidden\r\n\r\n")
            return
        self._outbound.last = None
        tunnel = self._gateway.request(self._peer, authority, host)
        target = self._outbound.last
        self._outbound.last = None
        if tunnel is None or target is None:
            if target is not None:
                target.close()
            conn.sendall(b"HTTP/1.1 403 Forbidden\r\n\r\n")
            return
        conn.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
        self._relay(conn, target, tunnel)

    def _relay(self, client, target, tunnel):
        try:
            while True:
                ready, _, _ = select.select([client, target], [], [], 1.0)
                if not ready:
                    if not self._gateway.poll():
                        return
                    continue
                for sock in ready:
                    try:
                        data = sock.recv(BLOCK)
                    except OSError:
                        return
                    if not data:
                        self._gateway.finish(tunnel)
                        return
                    if sock is client:
                        if not self._gateway.transfer(tunnel, sent=len(data)):
                            return
                        target.sendall(data)
                    else:
                        if not self._gateway.transfer(tunnel, received=len(data)):
                            return
                        client.sendall(data)
        except OSError:
            return
        finally:
            try:
                target.close()
            except OSError:
                pass
