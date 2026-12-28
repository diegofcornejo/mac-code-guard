"""Descarga simulada. No se arranca git ni se resuelve ningún nombre."""
import io
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/repos"))

from address import Refused, SITES, understand
from checkout import AccessRequired, CheckoutError, Refs, Revision, SSHProof, fetch, select
from egress import Endpoint, target
from guest.checkout import Omissions
from protocol import Run

TIP = "a" * 40
OTHER = "b" * 40
ADDRESS = understand("github.com/a/b")
IP = "93.184.216.34"


class Git:
    isolated = True
    pinned = True
    answers = (IP,)
    public = Refs("main", (("main", TIP),))
    fetched = verified = head = TIP
    objects = b"PACKdatos"
    cancelled = False
    omissions = Omissions(False, False)

    def __init__(self):
        self.routes = []
        self.ssh_routes = []
        self.proof_changes = {}
        self.downloads = []
        self.materialized = []
        self.stdin = []
        self.directory = None
        self.run = Run("fake", time.monotonic() + 60, {"read_bytes": 1000}, lambda: self.cancelled)

    def isolated_guest(self, run):
        return self.isolated

    def resolve(self, name):
        return self.answers

    def pin(self, run, route):
        self.routes.append(route)
        return self.pinned

    def pin_ssh(self, run, route):
        self.ssh_routes.append(route)
        proof = SSHProof(run.id, route.url, route.endpoint, "repo.example",
                         forwarding=False, redirects=False, inherited_config=False,
                         host_only=True, isolated_credentials=True)
        return proof._replace(**self.proof_changes)

    def refs(self, route, directory):
        if directory is not None:
            self.directory = Path(directory)
            self.mode = self.directory.stat().st_mode & 0o777
            return Refs("main", (("main", TIP),))
        if isinstance(self.public, Exception):
            raise self.public
        return self.public

    def download(self, route, directory, ref, policy):
        self.downloads.append((route, directory, ref, policy))
        return self.fetched

    def pack_tip(self, directory, commit):
        self.packed = (directory, commit)
        return io.BytesIO(self.objects)

    def import_stdin(self, blocks):
        self.stdin.extend(blocks)
        return TIP

    def verify_commit(self, commit):
        return self.verified

    def checkout_detached(self, commit, policy):
        self.materialized.append((commit, policy))
        return self.head

    def skipped(self):
        return self.omissions


class Checkout(unittest.TestCase):
    def setUp(self):
        self.git = Git()
        self.asked = []

    def accept(self, url):
        self.asked.append(url)
        return True

    def test_branch_moves(self):
        page = understand("github.com/a/b/tree/feature/x/src")
        self.git.public = Refs("main", (("feature", OTHER), ("feature/x", TIP)))
        self.assertEqual(select(page, self.git.public), Revision("feature/x", TIP))
        self.git.fetched = OTHER
        with self.assertRaises(CheckoutError):
            fetch(self.git.run, page, self.git)
        self.assertEqual(self.git.downloads[0][2], "refs/heads/feature/x")
        self.assertFalse(self.git.materialized)

    def test_invalid_refs(self):
        for heads in ((), (("main", TIP[:12]),), (("main", "0"*40),),
                      (("main", TIP), ("main", OTHER)), (("-main", TIP),)):
            with self.assertRaises(CheckoutError):
                select(ADDRESS, Refs(heads[0][0] if heads else "main", heads))

    def test_private_refused(self):
        self.git.public = AccessRequired()
        with self.assertRaises(CheckoutError):
            fetch(self.git.run, ADDRESS, self.git)
        self.assertIsNone(self.git.directory)
        self.assertFalse(self.git.downloads)

    def test_private(self):
        self.git.public = AccessRequired()
        result = fetch(self.git.run, ADDRESS, self.git, self.accept)
        self.assertEqual(result, Revision("main", TIP))
        self.assertEqual(self.asked, ["https://github.com/a/b.git"])
        self.assertEqual(self.git.mode, 0o700)
        self.assertFalse(self.git.directory.exists())
        route, directory, ref, policy = self.git.downloads[0]
        self.assertTrue(route.private)
        self.assertEqual(self.git.packed, (directory, TIP))
        self.assertEqual(b"".join(self.git.stdin), TIP.encode() + b"\nPACKdatos")
        self.assertEqual(self.git.materialized[0][0], TIP)

    def test_private_cancel(self):
        self.git.public = AccessRequired()
        def stop(directory, commit):
            self.git.cancelled = True
            return io.BytesIO(b"PACKdatos")
        self.git.pack_tip = stop
        with self.assertRaises(CheckoutError):
            fetch(self.git.run, ADDRESS, self.git, self.accept)
        self.assertFalse(self.git.directory.exists())
        self.assertFalse(self.git.stdin)

    def test_transfer_limit(self):
        self.git.public = AccessRequired()
        self.git.objects = b"PACK" + b"x"*1001
        with self.assertRaises(CheckoutError):
            fetch(self.git.run, ADDRESS, self.git, self.accept)
        self.assertFalse(self.git.materialized)
        self.assertFalse(self.git.directory.exists())

    def test_not_a_pack(self):
        self.git.public = AccessRequired()
        self.git.objects = b"configuracion local"
        with self.assertRaises(CheckoutError):
            fetch(self.git.run, ADDRESS, self.git, self.accept)
        self.assertFalse(self.git.stdin)
        self.assertFalse(self.git.directory.exists())

    def test_partial_transfer(self):
        self.git.public = AccessRequired()
        self.git.import_stdin = lambda blocks: TIP
        with self.assertRaises(CheckoutError):
            fetch(self.git.run, ADDRESS, self.git, self.accept)
        self.assertFalse(self.git.materialized)
        self.assertFalse(self.git.directory.exists())

    def test_redirect(self):
        def redirect(run, route):
            return route.redirects
        self.git.pin = redirect
        with self.assertRaises(CheckoutError):
            fetch(self.git.run, ADDRESS, self.git, self.accept)
        self.assertFalse(self.git.downloads)
        self.assertFalse(self.asked)

    def test_transport_error(self):
        self.git.public = CheckoutError("secreto")
        with self.assertRaises(CheckoutError) as error:
            fetch(self.git.run, ADDRESS, self.git, self.accept)
        self.assertNotIn("secreto", str(error.exception))

    def test_expired(self):
        self.git.run.deadline = 0
        with self.assertRaises(CheckoutError):
            fetch(self.git.run, ADDRESS, self.git, self.accept)
        self.assertFalse(self.git.routes)

    def test_ssh(self):
        for site in SITES:
            address = understand(f"git@{site}:a/b")
            fetch(self.git.run, address, self.git, self.accept)
            self.assertEqual(self.git.routes[-1].url, address.https)
        self.assertFalse(self.asked)
        self.assertEqual(len(self.git.routes), 3)

    def test_private_ssh(self):
        for host in (*SITES, "repo.example"):
            git = Git()
            git.public = AccessRequired()
            git.proof_changes = {"verified_host": host}
            address = understand(f"ssh://git@{host}/a/b")
            accepted = []
            def consent(url):
                self.assertFalse(git.ssh_routes)
                accepted.append(url)
                return True
            self.assertEqual(fetch(git.run, address, git, consent), Revision("main", TIP))
            self.assertEqual(accepted, [f"git@{host}:a/b.git"])
            self.assertEqual([r.url for r in git.routes], [address.https] if host in SITES else [])
            route, directory, ref, policy = git.downloads[0]
            self.assertEqual(git.ssh_routes, [route])
            self.assertEqual(route.url, accepted[0])
            self.assertEqual(route.endpoint, Endpoint(IP, 22))
            self.assertTrue(route.private)
            self.assertFalse(route.redirects or policy.inherit_config)
            self.assertEqual(Path(directory), git.directory)
            self.assertFalse(git.directory.exists())
            self.assertEqual(b"".join(git.stdin), TIP.encode() + b"\nPACKdatos")

    def test_ssh_refused(self):
        for host in (*SITES, "repo.example"):
            git = Git()
            git.public = AccessRequired()
            with self.assertRaises(CheckoutError):
                fetch(git.run, understand(f"git@{host}:a/b"), git)
            self.assertFalse(git.ssh_routes)
            self.assertIsNone(git.directory)
            self.assertFalse(git.downloads)

    def test_ssh_proof_required(self):
        for key, value in (("verified_host", "other.example"), ("run_id", "otro"),
                           ("url", "git@repo.example:a/c.git"), ("endpoint", Endpoint(IP, 443)),
                           ("endpoint", Endpoint("93.184.216.35", 22)), ("forwarding", True),
                           ("redirects", True), ("inherited_config", True), ("host_only", False),
                           ("isolated_credentials", False), ("forwarding", None), ("host_only", 1)):
            with self.subTest(key=key):
                git = Git()
                git.proof_changes = {key: value}
                with self.assertRaises(CheckoutError):
                    fetch(git.run, understand("git@repo.example:a/b"), git, self.accept)
                self.assertEqual(len(git.ssh_routes), 1)
                self.assertIsNone(git.directory)
                self.assertFalse(git.downloads or git.stdin)

    def test_ssh_no_proof(self):
        for proof in (None, True):
            git = Git()
            git.pin_ssh = lambda run, route: proof
            with self.assertRaises(CheckoutError):
                fetch(git.run, understand("git@repo.example:a/b"), git, self.accept)
            self.assertIsNone(git.directory)

    def test_ssh_destinations(self):
        with self.assertRaises(ValueError):
            target("repo.example", 22, self.git.resolve)
        for answers in ((), (IP, "127.0.0.1"), ("::1", IP), (IP,) * 65):
            self.git.answers = answers
            with self.assertRaises(CheckoutError):
                fetch(self.git.run, understand("git@repo.example:a/b"), self.git, self.accept)
            self.assertFalse(self.git.ssh_routes)
            self.assertIsNone(self.git.directory)

    def test_token(self):
        with self.assertRaises(Refused):
            understand("https://token@github.com/a/b")
        with self.assertRaises(CheckoutError):
            fetch(self.git.run, ADDRESS._replace(host="token@github.com"), self.git)
        self.assertFalse(self.git.routes)
        fetch(self.git.run, understand("github.com/a/b?token=secreto"), self.git)
        self.assertEqual(self.git.routes[0].url, ADDRESS.https)

    def test_no_credentials_on_failure(self):
        for key, value in (("answers", (IP, "10.0.0.1")), ("public", OSError("secreto")),
                           ("pinned", False), ("isolated", False), ("cancelled", True)):
            git = Git()
            setattr(git, key, value)
            with self.assertRaises(CheckoutError) as error:
                fetch(git.run, ADDRESS, git, self.accept)
            self.assertNotIn("secreto", str(error.exception))
            self.assertFalse(git.downloads)
            self.assertFalse(self.asked)

    def test_restricted(self):
        fetch(self.git.run, ADDRESS, self.git)
        route, directory, ref, policy = self.git.downloads[0]
        self.assertEqual(route.endpoint, Endpoint(IP, 443))
        self.assertFalse(route.redirects or route.private)
        self.assertIsNone(directory)
        self.assertEqual(policy.depth, 1)
        self.assertTrue(policy.bare)
        self.assertFalse(policy.hooks or policy.external_filters or policy.inherit_config)
        self.assertFalse(policy.submodules or policy.lfs)
        self.assertEqual(self.git.materialized, [(TIP, policy)])

    def test_guest_mismatch(self):
        for key in ("verified", "head"):
            git = Git()
            setattr(git, key, OTHER)
            with self.assertRaises(CheckoutError):
                fetch(git.run, ADDRESS, git)
            if key == "verified":
                self.assertFalse(git.materialized)

    def test_missing(self):
        self.git.omissions = Omissions(True, True)
        revision = fetch(self.git.run, ADDRESS, self.git)
        self.assertEqual(revision.missing, ("No se revisaron los submódulos.",
                                            "No se revisaron los archivos de Git LFS."))
