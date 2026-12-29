"""El instalador de Apple container: valor fijado, huella y firma, sin correr el instalador ni tocar la red."""
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/repos"))

import apple_installer

GOOD = (
    'Package "x":\n'
    '   Status: signed by a developer certificate issued by Apple for distribution\n'
    '   Notarization: trusted by the Apple notary service\n'
    '    1. Developer ID Installer: Apple Inc. - Containerization (UPBK2H6LZM)\n'
)


class Installer(unittest.TestCase):
    def test_fixed_version_and_url(self):
        self.assertEqual(apple_installer.VERSION, "1.8.0")
        self.assertEqual(
            apple_installer.URL,
            "https://github.com/apple/container/releases/download/1.8.0/container-1.8.0-installer-signed.pkg")
        self.assertEqual(apple_installer.SHA256,
                         "bfa054108ad09e93d338d5a1c3e78eb36b7520893e38650aad47ffefa984fe45")

    def test_sha256_of_a_file(self):
        import hashlib
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "x")
            with open(path, "wb") as stream:
                stream.write(b"hola")
            self.assertEqual(apple_installer.sha256(path), hashlib.sha256(b"hola").hexdigest())

    def signature(self, code, text):
        class Done:
            returncode = code
            stdout = text.encode()
        with mock.patch.object(apple_installer.subprocess, "run", return_value=Done()):
            return apple_installer.signature_ok("/x")

    def test_signature_requires_apple_team_and_notary(self):
        self.assertTrue(self.signature(0, GOOD))
        self.assertFalse(self.signature(1, GOOD))
        self.assertFalse(self.signature(0, GOOD.replace("trusted by the Apple notary service", "")))
        self.assertFalse(self.signature(0, GOOD.replace("(UPBK2H6LZM)", "(OTRO)")))
        self.assertFalse(self.signature(0, GOOD.replace("issued by Apple for distribution", "otra")))

    def test_a_plain_file_is_not_signed(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "falso.pkg")
            with open(path, "wb") as stream:
                stream.write(b"no es un pkg")
            self.assertFalse(apple_installer.signature_ok(path))

    def test_test_app_does_not_install_or_touch_the_network(self):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"MACGUARD_TEST_ROOT": "/prueba"}), redirect_stdout(out):
            code = apple_installer.main(["install"])
        self.assertEqual(code, 1)
        self.assertIn("La app de prueba no instala nada", out.getvalue())

    def test_usage(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(apple_installer.main([]), 2)


if __name__ == "__main__":
    unittest.main()
