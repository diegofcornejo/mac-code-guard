"""Lo que no se terminó de seguir no se da por conocido."""
from unittest.mock import patch

from test_repo_values import DOUBT, JS, PY, ValuesCase

import given
import others
import reader
import values
from orders import Orders


class TrackingTest(ValuesCase):
    def test_unknown_options_of_an_interpreter(self):
        self.check(DOUBT, JS, "function go(env: Record<string, string>, o: any) { spawn('node', ['a.js'], { ...o }); }",
                   path="a.ts")
        self.check("", JS, "function go(env: Record<string, string>) { spawn('node', ['a.js'], { cwd: '.' }); }",
                   path="a.ts")
        self.check(DOUBT, JS, "spawn('node', ['a.js'], options);",
                   "const input = t; const opts = { input }; spawn('node', ['a.js'], { ...opts });")

    def test_incomplete_module_tracking_is_not_proof(self):
        with patch.object(values, "MAX_VALUES", 0), self.assertRaises(given.TooMany):
            Orders("import path from 'path'; use(path);").names

    def test_incomplete_stream_tracking_is_not_proof(self):
        orders = Orders("const stream = child.stdin; stream.write(data);")
        with patch.object(values, "MAX_VALUES", 0), self.assertRaises(given.TooMany):
            orders._is_fed_told()

    def test_outside_names_are_bounded_even_across_files(self):
        scan = reader.Reader(str(self.base), reader.Limits())
        scan.has_container = True
        scan.inside.add("tools/setup.sh")
        with patch.object(reader, "MAX_OUTSIDE", 3):
            scan._names("echo echo echo tools", False)
            with self.subTest("repetidos"):
                self.assertFalse(scan._runs_only_inside("tools/setup.sh"))
            scan._names("one two three", False)
            self.assertLessEqual(len(scan.outside), 3)

    def test_timer_tracking_exhausted(self):
        with patch.object(others, "MAX_PLACES", 1):
            self.check(DOUBT, JS, "setInterval(t, 1);")

    def test_search_path_is_not_the_program(self):
        self.check(DOUBT, PY, "p = shutil.which('sh', 1, 'bin')\nsubprocess.run([p, 'a.sh'], input=t)")
