import contextlib
import errno
import io
import multiprocessing
import os
import stat
import subprocess
import sys
import tempfile
import tracemalloc
import unittest
from pathlib import Path
from unittest import mock

LIB = Path(__file__).resolve().parent.parent / "src" / "lib"
sys.path.insert(0, str(LIB))

import store as store_module  # noqa: E402
from store import FileTooLarge, LockTimeout, Store, UnsafePath  # noqa: E402


def increment_many(path):
    store = Store(path)
    for _ in range(50):
        with store.lock():
            store.write("count", str(int(store.read("count") or 0) + 1))


def hold_lock(path, held, release):
    with Store(path).lock():
        held.set()
        release.wait(30)


class StoreTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.data = self.tmp / "data"
        self.victim = self.tmp / "victim"
        self.victim.write_text("original")
        self.store = Store(str(self.data))

    def assert_all_operations_reject(self, name):
        for operation in (
            lambda: self.store.read(name),
            lambda: self.store.write(name, "x"),
            lambda: self.store.append(name, "x"),
            lambda: self.store.remove(name),
        ):
            with self.assertRaises(UnsafePath):
                operation()

    def test_missing_folder_is_created_private(self):
        self.assertEqual(stat.S_IMODE(self.data.stat().st_mode), 0o700)

    def test_open_folder_becomes_private(self):
        self.data.chmod(0o777)
        Store(str(self.data))
        self.assertEqual(stat.S_IMODE(self.data.stat().st_mode), 0o700)

    def test_write_then_read(self):
        self.store.write("status.json", "ñandú\r\n")
        self.assertEqual(self.store.read("status.json"), "ñandú\r\n")
        self.assertEqual(stat.S_IMODE((self.data / "status.json").stat().st_mode), 0o600)

    def test_bytes_are_written_as_they_are(self):
        self.store.write("a", b"\xe9\xff \r\n")
        self.assertEqual((self.data / "a").read_bytes(), b"\xe9\xff \r\n")

    def test_write_replaces_and_leaves_no_temporary(self):
        self.store.write("a", "largo largo")
        self.store.write("a", "b")
        self.assertEqual(self.store.read("a"), "b")
        self.assertEqual(os.listdir(self.data), ["a"])

    def test_failed_write_keeps_old_content(self):
        self.store.write("a", "old")
        with mock.patch("os.replace", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                self.store.write("a", "new")
        self.assertEqual(self.store.read("a"), "old")
        self.assertEqual(os.listdir(self.data), ["a"])

    def test_append_creates_private_file_and_adds(self):
        self.store.append("events.jsonl", "1\n")
        self.store.append("events.jsonl", "2\n")
        self.assertEqual(self.store.read("events.jsonl"), "1\n2\n")
        self.assertEqual(stat.S_IMODE((self.data / "events.jsonl").stat().st_mode), 0o600)

    def test_read_missing_is_none(self):
        self.assertIsNone(self.store.read("nada"))

    def test_read_tolerates_damaged_bytes(self):
        (self.data / "a").write_bytes(b"ok\n\xff\n")
        self.assertEqual(self.store.read("a"), "ok\n\ufffd\n")

    def test_remove(self):
        self.store.write("a", "x")
        self.store.remove("a")
        self.store.remove("a")
        self.assertEqual(os.listdir(self.data), [])

    def test_symlink_target_is_untouched(self):
        os.symlink(self.victim, self.data / "events.jsonl")
        self.assert_all_operations_reject("events.jsonl")
        self.assertEqual(self.victim.read_text(), "original")

    def test_dangling_symlink_creates_nothing(self):
        os.symlink(self.tmp / "new", self.data / "a")
        self.assert_all_operations_reject("a")
        self.assertFalse((self.tmp / "new").exists())

    def test_hardlink_is_rejected(self):
        os.link(self.victim, self.data / "events.jsonl")
        self.assert_all_operations_reject("events.jsonl")
        self.assertEqual(self.victim.read_text(), "original")

    def test_symlink_planted_after_the_check_is_not_followed(self):
        os.symlink(self.victim, self.data / "a")
        with mock.patch.object(Store, "_inspect"):
            with self.assertRaises(UnsafePath):
                self.store.append("a", "x")
        self.assertEqual(self.victim.read_text(), "original")

    def test_fifo_planted_after_the_check_is_rejected(self):
        os.mkfifo(self.data / "a")
        with mock.patch.object(Store, "_inspect"):
            for operation in (lambda: self.store.append("a", "x"), lambda: self.store.read("a")):
                with self.assertRaises(UnsafePath):
                    operation()

    def test_hardlink_swapped_in_only_while_opening_is_rejected(self):
        real_open = os.open
        name = self.data / "events.jsonl"

        def racing_open(path, flags, mode=0o777, *, dir_fd=None):
            with contextlib.suppress(FileNotFoundError):
                name.unlink()
            os.link(self.victim, name)
            fd = real_open(path, flags, mode, dir_fd=dir_fd)
            name.unlink()
            return fd

        self.store.write("events.jsonl", "own")
        with mock.patch("os.open", racing_open):
            for operation in (
                lambda: self.store.append("events.jsonl", "x"),
                lambda: self.store.read("events.jsonl"),
            ):
                with self.assertRaises(UnsafePath):
                    operation()
        self.assertEqual(self.victim.read_text(), "original")

    def test_read_survives_a_normal_write_while_opening(self):
        real_open = os.open
        self.store.write("a", "old")
        (self.tmp / "new").write_text("new")

        def open_then_replace(*args, **kwargs):
            fd = real_open(*args, **kwargs)
            with contextlib.suppress(FileNotFoundError):
                os.replace(self.tmp / "new", self.data / "a")
            return fd

        with mock.patch("os.open", open_then_replace):
            self.assertEqual(self.store.read("a"), "new")

    def test_creating_survives_a_missing_file_answer(self):
        real_open = os.open
        answers = []

        def missing_once(path, flags, mode=0o777, *, dir_fd=None):
            if flags & os.O_CREAT and not answers:
                answers.append(path)
                raise FileNotFoundError(errno.ENOENT, "No such file or directory")
            return real_open(path, flags, mode, dir_fd=dir_fd)

        def use_lock():
            with self.store.lock():
                self.store.append("in the lock", "x")

        with mock.patch("os.open", missing_once):
            for name, operation in (
                ("a", lambda: self.store.append("a", "x")),
                ("b", lambda: self.store.write("b", "x")),
                ("in the lock", use_lock),
            ):
                with self.subTest(name=name):
                    answers.clear()
                    operation()
                    self.assertEqual(len(answers), 1)
                    self.assertEqual(self.store.read(name), "x")

    def test_only_a_missing_file_that_is_being_created_is_tried_again(self):
        with mock.patch("os.open", side_effect=FileNotFoundError(errno.ENOENT, "x")) as opened:
            self.assertIsNone(self.store.read("a"))
            self.assertEqual(opened.call_count, 1)
            # Si nunca se puede crear, el error es el de macOS.
            self.assertRaises(FileNotFoundError, self.store.append, "a", "x")
        with mock.patch("os.open", side_effect=PermissionError(errno.EACCES, "x")) as opened:
            self.assertRaises(PermissionError, self.store.append, "a", "x")
            self.assertEqual(opened.call_count, 1)

    def test_read_has_a_size_limit(self):
        self.store.write("a", "1234")
        with mock.patch.object(store_module, "MAX_BYTES", 4):
            self.assertEqual(self.store.read("a"), "1234")
            self.store.append("a", "5")
            with self.assertRaises(FileTooLarge):
                self.store.read("a")

    def test_read_can_have_a_smaller_limit(self):
        self.store.write("a", "1234")
        self.assertEqual(self.store.read("a", 4), "1234")
        self.assertRaises(FileTooLarge, self.store.read, "a", 3)
        self.store.write("a", "x" * 1_000_000)
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        self.assertRaises(FileTooLarge, store_module.read_only, str(self.data), "a", 1000)
        self.assertLess(tracemalloc.get_traced_memory()[1], 100_000)  # no se lee completo

    def test_lines_are_read_one_by_one(self):
        self.store.write("a", b"uno\ndos \xff\n\ntres")
        self.assertEqual(list(self.store.lines("a", 15)), [b"uno\n", b"dos \xff\n", b"\n", b"tres"])
        self.assertRaises(FileTooLarge, list, self.store.lines("a", 14))
        self.assertRaises(FileNotFoundError, list, self.store.lines("b", 14))
        (self.data / "c").symlink_to(self.victim)
        self.assertRaises(UnsafePath, list, self.store.lines("c", 14))
        self.store.write("a", b"0123456789\n" * 100_000)
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        self.assertEqual(sum(map(len, self.store.lines("a", 1_100_000))), 1_100_000)
        self.assertLess(tracemalloc.get_traced_memory()[1], 200_000)

    def test_baseline_has_the_same_limit_when_it_is_written_and_read(self):
        """Su texto va a los hallazgos, y cualquier programa de la persona la puede cambiar."""
        limit = 1024 * 1024
        self.store.write("baseline.txt", "x" * limit)
        self.assertEqual(len(self.store.read("baseline.txt")), limit)
        self.assertRaises(FileTooLarge, self.store.write, "baseline.txt", "x" * (limit + 1))
        self.assertEqual(len(self.store.read("baseline.txt")), limit)  # queda la que había
        self.store.write("otro", "ñ" * limit)
        os.replace(self.data / "otro", self.data / "baseline.txt")
        self.assertRaises(FileTooLarge, self.store.read, "baseline.txt")

    def test_failed_write_reports_the_real_error_if_temporary_is_gone(self):
        def remove_then_fail(source, *args, **kwargs):
            (self.data / source).unlink()
            raise OSError("disk")

        with mock.patch("os.replace", side_effect=remove_then_fail):
            with self.assertRaisesRegex(OSError, "disk"):
                self.store.write("a", "x")

    def test_failed_write_reports_the_real_error_if_cleanup_fails(self):
        with mock.patch("os.replace", side_effect=OSError("disk")), mock.patch(
            "os.unlink", side_effect=PermissionError("cleanup")
        ):
            with self.assertRaisesRegex(OSError, "disk"):
                self.store.write("a", "x")

    def test_fifo_is_rejected_without_hanging(self):
        os.mkfifo(self.data / "a")
        self.assert_all_operations_reject("a")

    def test_other_owner_is_rejected(self):
        self.store.write("a", "x")
        with mock.patch("os.getuid", return_value=os.getuid() + 1):
            self.assert_all_operations_reject("a")
            with self.assertRaises(UnsafePath):
                Store(str(self.data))

    def test_lock_symlink_is_rejected(self):
        os.symlink(self.victim, self.data / "lock")
        with self.assertRaises(UnsafePath):
            with self.store.lock():
                pass

    def test_lock_excludes_other_processes(self):
        context = multiprocessing.get_context("fork")
        workers = [context.Process(target=increment_many, args=(str(self.data),)) for _ in range(3)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join()
        self.assertEqual(self.store.read("count"), "150")

    def test_lock_held_by_another_process_times_out(self):
        context = multiprocessing.get_context("fork")
        held, release = context.Event(), context.Event()
        holder = context.Process(target=hold_lock, args=(str(self.data), held, release))
        holder.start()
        self.addCleanup(holder.join)
        self.addCleanup(release.set)
        self.assertTrue(held.wait(10))
        with self.assertRaises(LockTimeout):
            with self.store.lock(timeout=0.2):
                self.fail("entró con el turno ocupado")
        release.set()
        with self.store.lock(timeout=10):
            pass

    def test_data_dir_symlink_is_rejected(self):
        os.symlink(self.data, self.tmp / "link")
        with self.assertRaises(UnsafePath):
            Store(str(self.tmp / "link"))

    def test_symlinked_parent_is_rejected_and_creates_nothing(self):
        (self.tmp / "elsewhere").mkdir()
        os.symlink(self.tmp / "elsewhere", self.tmp / "link")
        with self.assertRaises(UnsafePath):
            Store(str(self.tmp / "link" / "data"))
        self.assertEqual(os.listdir(self.tmp / "elsewhere"), [])

    def test_file_as_data_dir_is_rejected(self):
        with self.assertRaises(UnsafePath):
            Store(str(self.victim))

    def test_name_with_slash_is_rejected(self):
        for name in ("../x", "/etc/hosts", "a/b", "", ".", "..", "a\0b"):
            with self.subTest(name=name):
                self.assert_all_operations_reject(name)


class CommandLineTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name) / "l'été dev"

    def run_store(self, *args, text=""):
        return subprocess.run(
            [sys.executable, "-I", "-B", str(LIB / "store.py"), str(self.data), *args],
            input=text.encode(), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )

    def test_too_big_or_not_a_file_has_its_own_code(self):
        """No es cosa de permisos, y el consejo es otro."""
        self.assertEqual(self.run_store("write", "baseline.txt", text="x" * 1_100_000).returncode, 4)
        self.run_store("write", "otro", text="x" * 1_100_000)
        os.replace(self.data / "otro", self.data / "baseline.txt")
        self.assertEqual(self.run_store("read", "baseline.txt").returncode, 4)
        (self.data / "link").symlink_to("/etc/hosts")
        self.assertEqual(self.run_store("read", "link").returncode, 4)

    def test_write_read_remove(self):
        self.assertEqual(self.run_store("write", "a", text="línea\n").returncode, 0)
        self.assertEqual(self.run_store("read", "a").stdout.decode(), "línea\n")
        self.assertEqual(self.run_store("remove", "a").returncode, 0)
        self.assertEqual(self.run_store("read", "a").returncode, 1)

    def test_read_changes_nothing(self):
        self.assertEqual(self.run_store("read", "a").returncode, 1)
        self.assertFalse(self.data.exists())
        self.data.mkdir()
        self.data.chmod(0o755)
        self.assertEqual(self.run_store("read", "a").returncode, 1)
        self.assertEqual(stat.S_IMODE(self.data.stat().st_mode), 0o755)

    def test_unsafe_name_exits_4_without_traceback(self):
        result = self.run_store("write", "../x", text="x")
        self.assertEqual(result.returncode, 4)
        self.assertEqual(len(result.stderr.decode().splitlines()), 1)

    def test_oversized_file_exits_4_without_traceback(self):
        self.assertEqual(store_module.MAX_BYTES, 32 * 1024 * 1024)
        self.run_store("write", "a", text="x" * 1001)
        output, errors = io.TextIOWrapper(io.BytesIO()), io.StringIO()
        # Con el límite real, esta prueba pasaría de 64 MB de memoria.
        with mock.patch.object(store_module, "MAX_BYTES", 1000), mock.patch.object(
            sys, "argv", ["store.py", str(self.data), "read", "a"]
        ), contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            self.assertEqual(store_module.main(), 4)
        self.assertEqual(output.buffer.getvalue(), b"")
        self.assertEqual(len(errors.getvalue().splitlines()), 1)

    def test_no_error_exits_with_the_missing_file_code(self):
        for error in (MemoryError(), LockTimeout("x"), RuntimeError("x")):
            with self.subTest(error=error), mock.patch.object(
                store_module, "Store", side_effect=error
            ), mock.patch.object(sys, "argv", ["store.py", "data", "read", "a"]):
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(store_module.main(), 3)

    def test_wrong_usage_exits_2(self):
        self.assertEqual(self.run_store("append", "a").returncode, 2)


if __name__ == "__main__":
    unittest.main()
