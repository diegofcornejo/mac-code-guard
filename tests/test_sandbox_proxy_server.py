"""El proxy que escucha en la Mac, con conexiones locales: una keep-alive no bloquea a las demás."""
import socket
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/repos"))

import proxy_server

HOST = "127.0.0.1"


class FakeGateway:
    def __init__(self, outbound):
        self.requested = []
        self.finished = []
        self.flows = {}
        self.outbound = outbound
        self.lock = threading.Lock()

    def request(self, peer, authority, host):
        tunnel = object()
        self.outbound.connect(HOST, 443)  # deja el socket del destino en `outbound.last`
        with self.lock:
            self.requested.append(authority)
            self.flows[tunnel] = True
        return tunnel

    def poll(self):
        return True

    def transfer(self, tunnel, sent=0, received=0):
        return tunnel in self.flows

    def finish(self, tunnel):
        with self.lock:
            self.flows.pop(tunnel, None)
            self.finished.append(tunnel)


class EchoOutbound:
    """Conecta a un servidor de eco local y deja el socket como `last`, como el Outbound real."""

    def __init__(self, port):
        self.port = port
        self.last = None

    def connect(self, ip, port):
        sock = socket.create_connection((HOST, self.port), timeout=2)
        self.last = sock
        return sock.close


class Echo:
    def __init__(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind((HOST, 0))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self.echo, args=(conn,), daemon=True).start()

    def echo(self, conn):
        try:
            while True:
                data = conn.recv(1024)
                if not data:
                    return
                conn.sendall(data)
        except OSError:
            return
        finally:
            conn.close()

    def close(self):
        self.sock.close()


def headers(sock):
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = sock.recv(1024)
        if not chunk:
            break
        data += chunk
    return data.split(b"\r\n", 1)[0]


class Concurrent(unittest.TestCase):
    def setUp(self):
        self.echo = Echo()
        self.outbound = EchoOutbound(self.echo.port)
        self.gateway = FakeGateway(self.outbound)
        self.server = proxy_server.Server(self.gateway, object(), self.outbound)
        self.server.start()

    def tearDown(self):
        self.server.close()
        self.echo.close()

    def client(self):
        sock = socket.create_connection((HOST, self.server.port), timeout=3)
        sock.settimeout(3)
        return sock

    def test_keep_alive_does_not_block_the_next(self):
        first = self.client()
        first.sendall(b"CONNECT uno.example:443 HTTP/1.1\r\nHost: uno.example:443\r\n\r\n")
        self.assertEqual(headers(first), b"HTTP/1.1 200 Connection established")
        second = self.client()
        second.sendall(b"CONNECT dos.example:443 HTTP/1.1\r\nHost: dos.example:443\r\n\r\n")
        self.assertEqual(headers(second), b"HTTP/1.1 200 Connection established")
        second.sendall(b"hola")
        self.assertEqual(second.recv(1024), b"hola")
        first.sendall(b"adios")
        self.assertEqual(first.recv(1024), b"adios")
        first.close()
        second.close()
        self.assertEqual(self.gateway.requested, ["uno.example:443", "dos.example:443"])

    def test_a_client_that_does_not_send_does_not_block(self):
        idle = self.client()
        active = self.client()
        active.sendall(b"CONNECT tres.example:443 HTTP/1.1\r\nHost: tres.example:443\r\n\r\n")
        self.assertEqual(headers(active), b"HTTP/1.1 200 Connection established")
        active.close()
        idle.close()

    def test_without_gateway_it_is_403(self):
        server = proxy_server.Server(outbound=EchoOutbound(self.echo.port))
        server.start()
        try:
            sock = socket.create_connection((HOST, server.port), timeout=3)
            sock.settimeout(3)
            sock.sendall(b"CONNECT uno.example:443 HTTP/1.1\r\nHost: uno.example:443\r\n\r\n")
            self.assertEqual(headers(sock), b"HTTP/1.1 403 Forbidden")
            sock.close()
        finally:
            server.close()


if __name__ == "__main__":
    unittest.main()
