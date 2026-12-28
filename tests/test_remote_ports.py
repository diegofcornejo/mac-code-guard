"""Los puertos de acceso remoto, con conexiones de verdad.

Solo se llama a 127.0.0.1, y el 22, el 5900 y el 3283 nunca se llaman ni se reservan. `::ffff:127.0.0.1` es esa misma
dirección escrita en v6: no empieza con «127.», así que el programa la toma como una de la red y se puede probar entero sin
salir de esta Mac.
"""
import errno
import itertools
import resource
import signal
import socket
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

LIB = Path(__file__).resolve().parent.parent / "src" / "lib"
sys.path.insert(0, str(LIB))

import remote_ports  # noqa: E402

LOOPBACK = """lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 16384
\toptions=1203<RXCSUM,TXCSUM,TXSTATUS,SW_TIMESTAMP>
\tinet 127.0.0.1 netmask 0xff000000
\tinet6 ::1 prefixlen 128
\tinet6 fe80::1%lo0 prefixlen 64 scopeid 0x1
\tnd6 options=201<PERFORMNUD,DAD>
gif0: flags=8010<POINTOPOINT,MULTICAST> mtu 1280
"""
WIFI = """en0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
\toptions=6460<TSO4,TSO6,CHANNEL_IO,PARTIAL_CSUM,ZEROINVERT_CSUM>
\tether 02:00:5e:00:53:01
\tinet6 fe80::1c2b:3aff:fe4d:5e6f%en0 prefixlen 64 secured scopeid 0xb
\tinet 192.0.2.15 netmask 0xffffff00 broadcast 192.0.2.255
\tinet6 2001:db8:1::15 prefixlen 64 autoconf secured
\tinet6 2001:db8:1::abcd prefixlen 64 autoconf temporary
\tnd6 options=201<PERFORMNUD,DAD>
\tmedia: autoselect
\tstatus: active
"""
VPN = """utun0: flags=8051<UP,POINTOPOINT,RUNNING,MULTICAST> mtu 1500
\tinet6 fe80::d00d:1%utun0 prefixlen 64 scopeid 0x10
\tnd6 options=201<PERFORMNUD,DAD>
utun4: flags=8051<UP,POINTOPOINT,RUNNING,MULTICAST> mtu 1420
\tinet 198.51.100.7 --> 198.51.100.7 netmask 0xffffffff
"""
# Una Mac en una red, en la que su dirección es 127.0.0.1.
ONLINE = LOOPBACK + "en0: flags=8863<UP> mtu 1500\n\tinet6 fe80::1:2%en0 prefixlen 64\n\tinet6 ::ffff:127.0.0.1 prefixlen 64\n"
CLOSED = 1  # nadie atiende ahí


class RemotePortsTest(unittest.TestCase):
    def setUp(self):
        signal.alarm(30)  # nada de aquí puede quedarse esperando
        self.addCleanup(signal.alarm, 0)

    def bind(self, address="127.0.0.1", *options):
        """Un puerto que alguien tiene y no atiende: macOS no le contesta a quien llama."""
        server = socket.socket(socket.AF_INET6 if ":" in address else socket.AF_INET)
        self.addCleanup(server.close)
        for option in options:
            server.setsockopt(*option)
        server.bind((address, 0))
        server.settimeout(5)
        return server, server.getsockname()[1]

    def listen(self, address="127.0.0.1"):
        server, port = self.bind(address)
        server.listen()
        return server, port

    def run_program(self, *ports, said=ONLINE, files=256):
        """Lo que imprime el programa y su código, sin poder abrir más archivos que esos. No puede mostrar ningún error."""
        result = subprocess.run(
            [sys.executable, "-I", "-B", str(LIB / "remote_ports.py"), *map(str, ports)],
            input=said, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=20, env={},
            preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_NOFILE, (files, files)))
        self.assertEqual(result.stderr, "")
        return result.stdout, result.returncode

    def assertNoCall(self, server):
        server.settimeout(0.2)
        with self.assertRaises(socket.timeout):
            server.accept()

    def test_open_and_closed(self):
        _, first = self.listen()
        _, second = self.listen()
        self.assertEqual(self.run_program(CLOSED), ("", 0))
        self.assertEqual(self.run_program(first), (f"{first}\n", 0))
        self.assertEqual(self.run_program(first, CLOSED, second), (f"{first}\n{second}\n", 0))

    def test_no_answer_is_not_known(self):
        _, silent = self.bind()
        self.assertEqual(self.run_program(silent), ("", 3))

    def test_one_that_does_not_answer_does_not_hide_the_others(self):
        _, port = self.listen()
        _, silent = self.bind()
        self.assertEqual(self.run_program(silent, port, CLOSED), (f"{port}\n", 3))

    def test_all_the_calls_share_one_limit(self):
        silent = [self.bind()[1] for _ in range(6)]
        started = time.monotonic()
        ports = remote_ports.call(["127.0.0.1", "::ffff:127.0.0.1"], silent, limit=0.5)
        self.assertLess(time.monotonic() - started, 3)  # una tras otra serían 6
        self.assertEqual(ports, dict.fromkeys(silent))
        self.assertEqual(remote_ports.LIMIT, 2)

    def test_does_not_wait_when_everybody_answers(self):
        _, port = self.listen()
        self.assertEqual(remote_ports.call(["127.0.0.1"], [port, CLOSED], limit=1000), {port: True, CLOSED: False})

    def test_says_nothing_and_hangs_up(self):
        server, port = self.listen()
        remote_ports.call(["127.0.0.1"], [port])
        connection, _ = server.accept()
        with connection:
            connection.settimeout(5)
            self.assertEqual(connection.recv(100), b"")  # el otro lado cerró, y antes no mandó nada
        self.assertNoCall(server)  # y fue una sola vez

    def test_each_address_is_called(self):
        server, port = self.listen()
        remote_ports.call(["127.0.0.1", "::ffff:127.0.0.1"], [port])
        for _ in range(2):
            server.accept()[0].close()

    def test_what_the_answers_mean(self):
        refused = errno.ECONNREFUSED
        for codes, expected in (
            ({0}, True), ({0, refused}, True), ({0, None}, True), ({0, errno.EHOSTUNREACH, None}, True),
            ({refused}, False),
            ({refused, None}, None), ({refused, errno.EADDRNOTAVAIL}, None), ({None}, None), ({errno.ETIMEDOUT}, None),
            ({errno.EHOSTUNREACH}, None), (set(), None),
        ):
            with self.subTest(codes=codes):
                self.assertIs(remote_ports.is_open(codes), expected)

    def test_addresses_that_another_computer_can_use(self):
        self.assertEqual(
            remote_ports.network_addresses(LOOPBACK + WIFI + VPN),
            ["192.0.2.15", "2001:db8:1::15", "2001:db8:1::abcd", "198.51.100.7"])
        self.assertEqual(remote_ports.network_addresses(LOOPBACK), [])

    def test_each_address_is_once_and_is_an_address(self):
        """Python buscaría un nombre en internet antes de llamar, sin límite de tiempo."""
        self.assertEqual(remote_ports.network_addresses(WIFI + WIFI), remote_ports.network_addresses(WIFI))
        for strange in ("cafe.de", "dead", "...", ":", "1.2.3", "192.0.2.256", "2001:db8:::1"):
            with self.subTest(strange=strange):
                self.assertEqual(remote_ports.addresses(f"en0: flags=8863<UP>\n\tinet {strange} netmask 0xffffff00\n"), [])
        self.assertEqual(remote_ports.addresses("en0:\n\n \n\tinet\n 192.0.2.15\n"), [])  # no sigue en otra línea

    def test_only_for_this_mac_does_not_count(self):
        """Como un túnel de ssh."""
        _, port = self.listen("::1")
        self.assertEqual(self.run_program(port), ("", 0))

    def test_free_port_is_closed_and_is_not_called(self):
        """Ni la red, ni una VPN, ni un firewall que no contesta: si nadie tiene el puerto, no importa nada de eso."""
        with mock.patch.object(socket.socket, "listen", side_effect=AssertionError("escuchó")):
            self.assertTrue(remote_ports.is_free(CLOSED))
        for said in (ONLINE, LOOPBACK, LOOPBACK + VPN, ""):
            with self.subTest(said=said):
                self.assertEqual(self.run_program(CLOSED, 2, 3, said=said), ("", 0))

    def test_port_that_somebody_has_is_not_free(self):
        shared = [(socket.SOL_SOCKET, option, 1) for option in (socket.SO_REUSEADDR, socket.SO_REUSEPORT)]
        both = (socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        for address, *options in (("127.0.0.1",), ("127.0.0.1", *shared), ("0.0.0.0", *shared), ("::1",), ("::", both),
                                  ("::", *shared)):
            with self.subTest(address=address, options=options):
                server, port = self.bind(address, *options)  # sin atender: nada de esto queda abierto a la red
                self.assertFalse(remote_ports.is_free(port))
                server.close()
                self.assertTrue(remote_ports.is_free(port))
                self.assertTrue(remote_ports.is_free(port))  # y no se queda con él

    def test_any_other_error_is_not_free(self):
        for error in (errno.EMFILE, errno.EACCES, errno.EADDRNOTAVAIL):
            with self.subTest(error=error), mock.patch.object(socket, "socket", side_effect=OSError(error, "x")):
                self.assertFalse(remote_ports.is_free(CLOSED))

    def test_without_network(self):
        server, port = self.listen()
        self.assertEqual(self.run_program(port, said=LOOPBACK), ("", 4))
        self.assertEqual(self.run_program(CLOSED, port, said=LOOPBACK), ("", 4))
        self.assertNoCall(server)

    def test_without_the_addresses_nothing_is_known(self):
        server, port = self.listen()
        for said in ("", "\n", "ifconfig: interface does not exist\n", "en0: flags=8863<UP> mtu 1500\n",
                     "en0: flags=8863<UP> mtu 1500\n\tinet cafe.de netmask 0xffffff00\n", "\n" * 60_000, "\t\n" * 30_000):
            with self.subTest(said=said[:80]):
                self.assertEqual(self.run_program(port, said=said), ("", 1))
        self.assertNoCall(server)

    def test_strange_text_does_not_make_it_wait(self):
        _, port = self.listen()
        for strange in ("\n" * 60_000, "\t\n" * 30_000, " " * 60_000, "\tinet ...\n" * 6_000, "\tinet cafe.de\n" * 4_000):
            with self.subTest(strange=strange[:12]):
                started = time.process_time()  # solo lo que trabaja este programa: una Mac ocupada no lo cambia
                self.assertEqual(remote_ports.addresses(strange), [])
                self.assertLess(time.process_time() - started, 1)
                self.assertEqual(self.run_program(port, said=strange + "\n" + ONLINE), (f"{port}\n", 0))

    def test_what_does_not_end_is_stopped(self):
        """La vigilancia lo espera sin límite: tiene que cortarlo el sistema."""
        self.assertEqual(remote_ports.MAX_SECONDS, 30)
        code = "import sys; sys.path.insert(0, sys.argv.pop(1)); import remote_ports; remote_ports.MAX_SECONDS = 1; " \
               "remote_ports.main(['1'])"
        with subprocess.Popen([sys.executable, "-I", "-B", "-c", code, str(LIB)], stdin=subprocess.PIPE, env={}) as program:
            self.assertEqual(program.wait(timeout=10), -signal.SIGALRM)  # nadie termina de escribirle

    def test_too_many_addresses_do_not_lose_what_was_found(self):
        """launchd deja abrir 256 archivos a la vez."""
        _, first = self.listen()
        _, second = self.listen()
        zeros = itertools.islice(itertools.product(("0", "00", "000"), repeat=5), 90)  # la misma dirección, escrita de 90 formas
        said = LOOPBACK + "".join(f"\tinet6 {':'.join(zero)}:ffff:7f00:1 prefixlen 64\n" for zero in zeros)
        self.assertEqual(self.run_program(first, second, CLOSED, said=said, files=40), (f"{first}\n", 3))

    def test_wrong_usage(self):
        for ports in ([], ["x"], ["22x"], ["-1"], ["123456"], [""]):
            result = subprocess.run(
                [sys.executable, "-I", "-B", str(LIB / "remote_ports.py"), *ports], input=LOOPBACK, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, universal_newlines=True, timeout=20, env={})
            with self.subTest(ports=ports):
                self.assertEqual((result.stdout, result.returncode), ("", 2))
                self.assertTrue(result.stderr.startswith("Uso: remote_ports.py PUERTO"))


if __name__ == "__main__":
    unittest.main()
