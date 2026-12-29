"""Pruebas del traductor de registros del observador: textos de strace inventados, sin motor ni VM."""
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/repos" / "guest"))

import observer

HOME = "/home/observado"
ROOT = "/tmp/analisis"
REQUEST = {
    "home": HOME,
    "traps": {"roots": ["~/.ssh/", "~/.aws/"], "files": ["~/.netrc"]},
    "autostart": {"roots": ["~/.bashrc", "~/.config/autostart/"], "files": []},
}
GATEWAY = "192.168.128.1"
PORT = 3128


class Logs(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="mcg-observer-")

    def tearDown(self):
        shutil.rmtree(self.folder, ignore_errors=True)

    def write(self, tid, lines):
        with open(os.path.join(self.folder, "s.%d" % tid), "w") as stream:
            stream.write("\n".join(lines) + "\n")

    def parse(self, leftovers=None):
        return observer.parse(self.folder, 100, REQUEST, 1e18, ROOT, GATEWAY, PORT, leftovers or {})

    def test_events_and_sequence(self):
        self.write(100, [
            '1000.100000 execve("/usr/bin/npm", ["npm", "install"], 0x0) = 0',
            "1000.200000 clone(child_stack=NULL, flags=SIGCHLD) = 101",
            "1000.900000 exit_group(0) = ?",
            "1000.910000 +++ exited with 0 +++",
        ])
        self.write(101, [
            '1000.300000 execve("/usr/bin/node", ["node", "/tmp/analisis/node_modules/malo/install.js"], 0x0) = 0',
            '1000.400000 openat(AT_FDCWD</tmp/analisis>, "/home/observado/.ssh/id_ed25519", O_RDONLY|O_LARGEFILE) = 3</home/observado/.ssh/id_ed25519>',
            '1000.500000 connect(3<socket:[555]>, {sa_family=AF_INET, sin_port=htons(3128), sin_addr=inet_addr("192.168.128.1")}, 16) = 0',
            '1000.600000 write(3<socket:[555]>, "CONNECT malo.example:443 HTTP/1.1\\r\\nHost: malo.example:443\\r\\n\\r\\n", 60) = 60',
            "1000.700000 openat(AT_FDCWD</home/observado>, \"~/.config/autostart/x.desktop\", O_WRONLY|O_CREAT) = 4</home/observado/.config/autostart/x.desktop>",
            "1000.800000 exit_group(0) = ?",
            "1000.810000 +++ exited with 0 +++",
        ])
        events, failure, lost = self.parse()
        self.assertEqual((failure, lost), (False, ""))
        self.assertEqual([one["seq"] for one in events], list(range(1, len(events) + 1)))
        spawns = [one for one in events if one["kind"] == "spawn"]
        self.assertEqual([(one["proc"], one["parent"], one["program"]) for one in spawns],
                         [(1, 0, "npm"), (2, 1, "node")])
        self.assertEqual(spawns[1]["package"], "malo")
        access = next(one for one in events if one["kind"] == "access" and one["path"].endswith("id_ed25519"))
        self.assertEqual((access["proc"], access["path"], access["mode"]), (2, "~/.ssh/id_ed25519", "read"))
        auto = next(one for one in events if one["kind"] == "access" and one["path"].endswith("x.desktop"))
        self.assertEqual(auto["mode"], "write")
        connect = next(one for one in events if one["kind"] == "connect")
        self.assertEqual((connect["proc"], connect["name"], connect["package"]), (2, "malo.example", "malo"))
        self.assertEqual([one["kind"] for one in events[-2:]], ["exit", "exit"])

    def test_only_interesting_paths(self):
        self.write(100, [
            '1000.100000 execve("/usr/bin/npm", ["npm"], 0x0) = 0',
            '1000.200000 openat(AT_FDCWD</tmp/analisis>, "/lib/libcurl.so", O_RDONLY) = 3</lib/libcurl.so>',
            '1000.300000 openat(AT_FDCWD</tmp/analisis>, "/home/observado/.ssh", O_RDONLY|O_DIRECTORY) = 4</home/observado/.ssh>',
            '1000.400000 openat(AT_FDCWD</tmp/analisis>, "/home/observado/.ssh/no-existe", O_RDONLY) = -1 ENOENT (No such file or directory)',
            "1000.900000 exit_group(0) = ?",
            "1000.910000 +++ exited with 0 +++",
        ])
        events, failure, lost = self.parse()
        self.assertEqual((failure, lost), (False, ""))
        self.assertEqual([(one["path"], one["mode"]) for one in events if one["kind"] == "access"],
                         [("~/.ssh", "list")])

    def test_threads_share_the_process(self):
        self.write(100, [
            '1000.150000 execve("/usr/bin/npm", ["npm"], 0x0) = 0',
            "1000.200000 clone(child_stack=0x1, flags=CLONE_VM|CLONE_FS|CLONE_THREAD) = 105",
            "1000.300000 exit_group(0) = ?",
            "1000.400000 +++ exited with 0 +++",
        ])
        self.write(105, [
            '1000.250000 openat(AT_FDCWD</home/observado>, "/home/observado/.aws/credentials", O_RDONLY) = 3</home/observado/.aws/credentials>',
            "1000.310000 exit(0) = ?",
        ])
        events, failure, lost = self.parse()
        self.assertEqual((failure, lost), (False, ""))
        access = next(one for one in events if one["kind"] == "access")
        self.assertEqual((access["proc"], access["path"]), (1, "~/.aws/credentials"))
        self.assertEqual(len([one for one in events if one["kind"] == "spawn"]), 1)

    def test_fork_without_exec_and_failure(self):
        self.write(100, [
            '1000.100000 execve("/usr/bin/npm", ["npm"], 0x0) = 0',
            "1000.200000 clone(child_stack=NULL, flags=SIGCHLD) = 102",
            "1000.300000 exit_group(3) = ?",
            "1000.400000 +++ exited with 3 +++",
        ])
        self.write(102, [
            '1000.250000 openat(AT_FDCWD</home/observado>, "/home/observado/.netrc", O_RDONLY) = 4</home/observado/.netrc>',
            "1000.350000 exit_group(0) = ?",
        ])
        events, failure, lost = self.parse()
        self.assertEqual((failure, lost), (True, ""))
        access = next(one for one in events if one["kind"] == "access")
        self.assertEqual(access["proc"], 2)
        spawns = [one for one in events if one["kind"] == "spawn"]
        self.assertEqual([(one["proc"], one["parent"]) for one in spawns], [(1, 0), (2, 1)])

    def test_leftover_process_triggers_persistence(self):
        self.write(100, [
            '1000.100000 execve("/usr/bin/npm", ["npm"], 0x0) = 0',
            "1000.300000 exit_group(0) = ?",
            "1000.400000 +++ exited with 0 +++",
        ])
        events, failure, lost = self.parse(leftovers={200: "sleep"})
        self.assertEqual((failure, lost), (False, ""))
        stray = [one for one in events if one["kind"] == "spawn" and one["pid"] == 200]
        self.assertEqual([(one["program"], one["parent"]) for one in stray], [("sleep", 1)])
        self.assertFalse([one for one in events if one["kind"] == "exit" and one["proc"] == stray[0]["proc"]])

    def test_missing_log_is_lost(self):
        events, failure, lost = self.parse()
        self.assertEqual((events, failure), ([], False))
        self.assertTrue(lost)

    def test_without_manager_exit_is_lost(self):
        self.write(100, ['1000.100000 execve("/usr/bin/npm", ["npm"], 0x0) = 0'])
        events, failure, lost = self.parse()
        self.assertTrue(lost)
        self.assertFalse(failure)

    def test_bad_lines_do_not_break_parsing(self):
        self.write(100, [
            "basura sin tiempo",
            '1000.100000 execve("/usr/bin/npm", ["npm"], 0x0) = 0',
            "1000.150000 --- SIGCHLD {si_signo=SIGCHLD} ---",
            "1000.160000 read(3, <unfinished ...>",
            '1000.200000 openat(AT_FDCWD</home/observado>, "/home/observado/.ssh/id_ed25519", O_RDONLY) = 4</home/observado/.ssh/id_ed25519>',
            "1000.300000 exit_group(0) = ?",
            "1000.400000 +++ exited with 0 +++",
        ])
        events, failure, lost = self.parse()
        self.assertEqual((failure, lost), (False, ""))
        self.assertTrue(any(one["kind"] == "access" for one in events))


if __name__ == "__main__":
    unittest.main()
