"""Pruebas de src/npm-guard/yarn_order.py: qué va a hacer una orden de yarn, según cuál corre."""
import sys
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent / "src"
sys.path[:0] = [str(SOURCE / "npm-guard"), str(SOURCE / "lib")]

from yarn_order import CREATE, GLOBAL, INIT, PLUGIN, PROJECT, RUN, Order, as_npm, created, read_order  # noqa: E402

ANY = (0, 1, 2, 3, 4)
NEWER = (0, 2, 3, 4)


class OrderTest(unittest.TestCase):
    def orders(self, majors, lines, *fields):
        for line, *expected in lines:
            for major in majors:
                with self.subTest(line=line, major=major):
                    found = read_order(line.split(), major)
                    self.assertEqual("", found.odd)
                    self.assertEqual(expected, [getattr(found, field) for field in fields])

    def test_what_installs_the_project(self):
        self.orders(ANY, (
            ("", PROJECT, ()), ("install", PROJECT, ()), ("--frozen-lockfile", PROJECT, ()), ("install --mutex file", PROJECT,
            ()),
            ("remove x", PROJECT, ()), ("remove -W x y", PROJECT, ()), ("upgrade-interactive", PROJECT, ()),
            ("unplug x", PROJECT, ()), ("workspace app install", PROJECT, ()), ("workspace app remove x", PROJECT, ()),
        ), "kind", "packages")
        self.orders((0, 1), (
            ("import", PROJECT, ()), ("upgrade", PROJECT, ()), ("upgrade x y", PROJECT, ()), ("upgradeInteractive", PROJECT,
            ()),
            ("upgrade --pattern x", PROJECT, ()), ("upgrade --scope @a -L", PROJECT, ()),
            ("--production true install", PROJECT, ()),
        ), "kind", "packages")
        self.orders(NEWER, (
            ("dedupe", PROJECT, ()), ("dedupe -s highest x", PROJECT, ()), ("rebuild x", PROJECT, ()), ("link ../a", PROJECT,
            ()),
            ("unlink ../a", PROJECT, ()), ("version patch", PROJECT, ()), ("search", PROJECT, ()), ("up", PROJECT, ()),
            ("up * @babel/*", PROJECT, ()), ("workspaces focus a b", PROJECT, ()), ("set resolution x@npm:1 npm:2", PROJECT,
            ()),
            ("pack --install-if-needed", PROJECT, ()),
        ), "kind", "packages")

    def test_what_names_a_package(self):
        self.orders(ANY, (
            ("add x", PROJECT, ("x",)), ("add x @a/b@1 y@next", PROJECT, ("x", "@a/b@1", "y@next")), ("add -D x", PROJECT,
            ("x",)),
            ("add x -D", PROJECT, ("x",)), ("add -DE x", PROJECT, ("x",)), ("add -W --exact x", PROJECT, ("x",)),
            ("add -- x", PROJECT, ("x",)), ("add -D -- x -y", PROJECT, ("x", "-y")),
            ("add --registry=https://a.example x", PROJECT, ("x",)),
            ("add --nueva x", PROJECT, ("x",)),  # si yarn no la conoce, es mejor revisar de más
            ("workspace app add x", PROJECT, ("x",)), ("workspace app workspace b add -D x", PROJECT, ("x",)),
            ("create vite", CREATE, ("vite",)), ("create vite app --template x", CREATE, ("vite",)),
            ("create --silent vite app", CREATE, ("vite",)),
        ), "kind", "packages")
        self.orders((0, 1), (
            ("add --cache-folder a x", PROJECT, ("x",)), ("--registry a add x", PROJECT, ("x",)),
            ("upgrade x@^2 y", PROJECT, ("x@^2",)), ("upgrade -L x y", PROJECT, ("x", "y")), ("upgrade x --latest", PROJECT,
            ("x",)),
            ("upgrade @a/b @a/b@3", PROJECT, ("@a/b@3",)), ("global add x y@1", GLOBAL, ("x", "y@1")),
            ("global add --prefix a x", GLOBAL, ("x",)), ("--global-folder a global add x", GLOBAL, ("x",)),
            ("global upgrade x@1", GLOBAL, ("x@1",)), ("global upgrade --latest x", GLOBAL, ("x",)),
            ("global _add x", GLOBAL, ("x",)), ("global .add- x", GLOBAL, ("x",)), ("global _upgrade x@1", GLOBAL, ("x@1",)),
            ("global upgrade-interactive", GLOBAL, ()), ("global upgrade-interactive --latest x", GLOBAL, ()),
            ("global upgrade_interactive x", GLOBAL, ()),
            ("global remove x", GLOBAL, ()), ("global _remove x y", GLOBAL, ()),  # vuelve a enlazar los que quedan
        ), "kind", "packages")
        self.orders(NEWER, (
            ("add --mode skip-build x", PROJECT, ("x",)), ("up x", PROJECT, ("x",)), ("up x @babel/*", PROJECT, ("x",)),
            ("up -R x", PROJECT, ("x",)),
            ("up x@^2 -E --mode=skip-build", PROJECT, ("x@^2",)), ("dlx x", RUN, ("x",)), ("dlx x -p y", RUN, ("x",)),
            ("dlx -q x@1 z", RUN, ("x@1",)), ("dlx -p x -p @a/b z y", RUN, ("x", "@a/b")), ("dlx --package=x z", RUN, ("x",)),
            ("init x", INIT, ("x",)), ("init -y x -p z", INIT, ("x",)),
            ("workspaces foreach -A -p add x", PROJECT, ("x",)), ("workspaces foreach --from a --jobs 3 -v up x", PROJECT,
            ("x",)),
        ), "kind", "packages")
        self.orders((2, 3, 4), (
            ("create -p x y", RUN, ("x",)), ("create --package=x y", RUN, ("x",)), ("dedupe --check --no-check", PROJECT, ()),
            ("workspaces foreach -A -- dlx x", RUN, ("x",)), ("dlx -- x", RUN, ("x",)),
        ), "kind", "packages")

    def test_what_installs_nothing(self):
        self.orders(ANY, (
            ("dev", "", ()), ("run dev", "", ()), ("run add x", "", ()), ("dev add x", "", ()), ("dev --cwd a --rara", "", ()),
            ("node x.js", "", ()), ("exec vite", "", ()), ("-v", "", ()), ("--version", "", ()), ("--help", "", ()),
            ("-h", "", ()),
            ("add --help", "", ()), ("help add", "", ()), ("set version stable", "", ()), ("config set x y", "", ()),
            ("why x", "", ()), ("workspace app dev", "", ()), ("workspace app run add", "", ()), ("workspace", "", ()),
            ("workspace app", PROJECT, ()), ("workspaces run add", "", ()), ("pack", "", ()), ("@a/b add x", "", ()),
        ), "kind", "packages")
        self.orders((1,), (
            ("dlx x", "", ()), ("up x", "", ()), ("dedupe", "", ()), ("link x", "", ()), ("version", "", ()), ("init", "", ()),
            ("init -y", "", ()), ("global bin", "", ()), ("global list", "", ()), ("a/b add x", "", ()), ("rebuild", "",
            ()),
            ("global upgradeInteractive", "", ()),  # ahí yarn 1 no entiende las mayúsculas
        ), "kind", "packages")
        self.orders((2, 3, 4), (
            ("upgrade x@1", "", ()), ("global add x", "", ()), ("import", "", ()), ("dedupe --check", "", ()),
            ("dedupe -c", "", ()),
            ("workspaces foreach -A run build", "", ()), ("workspaces foreach -Apt build add x", "", ()),
            ("workspaces list", "", ()),
            ("plugin import typescript", "", ()),
        ), "kind", "packages")

    def test_what_starts_a_project(self):
        self.orders((0, 4), (("init", INIT, ()), ("init -p -w", INIT, ()), ("init -2", INIT, ()), ("init -n x", INIT, ())),
                    "kind", "packages")
        self.orders((1,), (("init -2", INIT, ()), ("init -i berry", INIT, ()), ("init -y --install=next", INIT, ()),
                           ("init -y2", INIT, ())), "kind", "packages")
        # Hasta la 3, crearlo no instala nada
        self.orders((2, 3), (("init", "", ()), ("init -2", INIT, ()), ("init -i", INIT, ())), "kind", "packages")

    def test_where_it_runs(self):
        self.orders(ANY, (
            ("--cwd a add x", ("a",), ("add", "x")), ("--cwd=a", ("a",), ()), ("add x --cwd a", ("a",), ("add", "x")),
            ("--cwd a dev --cwd b", ("a",), ("dev", "--cwd", "b")), ("--cwd a --version", ("a",), ("--version",)),
            ("dev --cwd b", (), ("dev", "--cwd", "b")),
            ("--cwd a workspace x add y", ("a",), ("workspace", "x", "add", "y")),
        ), "folders", "words")
        self.orders((1,), (("add -- x --cwd a", (), ("add", "--", "x", "--cwd", "a")),), "folders", "words")
        self.orders(NEWER, (
            ("a/b add x", ("a/b",), ("add", "x")), ("./a", ("./a",), ()), ("--cwd a ../b add x", ("a", "../b"), ("add", "x")),
            ("@a/b/c dev", ("@a/b/c",), ("dev",)),
            ("pack --install-if-needed --cwd a", ("a",), ("pack", "--install-if-needed")),
            ("workspaces foreach --cwd a -A add x", ("a",), ("workspaces", "foreach", "-A", "add", "x")),
            ("plugin import ./x.js --cwd a", ("a",), ("plugin", "import", "./x.js")),
            ("set resolution --cwd a x y", ("a",), ("set", "resolution", "x", "y")),
            ("plugin import from sources --cwd a --repository b", ("a",),
             ("plugin", "import", "from", "sources", "--repository", "b")),
        ), "folders", "words")

    def test_what_is_asked_of_the_wait_and_of_the_scripts(self):
        self.orders(ANY, (
            ("add x --no-time-gate", True, False), ("add --no-time-gate x", True, False), ("--no-time-gate", True, False),
            ("workspace app add x --no-time-gate", True, False), ("add x -- --no-time-gate", False, False),
            ("create --no-time-gate x", True, False), ("create x --no-time-gate", False, False),
            ("dev --no-time-gate", False, False),
            ("install --mode=otra", False, False), ("create x --mode=skip-build", False, False),
        ), "skips_wait", "skips_build")
        self.orders((1,), (("install --mode=skip-build", False, False),), "skips_wait", "skips_build")
        self.orders((0, 3, 4), (
            ("install --mode=skip-build", False, True), ("add --mode skip-build x", False, True),
            ("install --mode=update-lockfile", False, True), ("install --skip-builds", False, False),
        ), "skips_wait", "skips_build")
        self.orders((2,), (
            ("install --mode=skip-build", False, False), ("install --skip-builds", False, True), ("--skip-builds", False, True),
        ), "skips_wait", "skips_build")

    def test_what_is_written_in_the_order(self):
        for line, expected in (
            ("add x --registry https://a.example/", ("--registry=https://a.example/",)),
            ("add x --registry=https://a.example/", ("--registry=https://a.example/",)),
            ("--ignore-scripts add x", ("--ignore-scripts=true",)), ("install", ()), ("create x --registry=y", ()),
        ):
            for major in (0, 1):
                with self.subTest(line=line, major=major):
                    self.assertEqual(expected, read_order(line.split(), major).written)
            with self.subTest(line=line, major=4):  # los más nuevos no las usan
                self.assertEqual((), read_order(line.split(), 4).written)

    def test_where_an_option_can_be_added(self):
        """La que frena los scripts, --mode=skip-build o --skip-builds, va al final."""
        for major, line, expected in (
            (4, "", True), (4, "install --immutable", True), (4, "add x", True), (4, "up x", True), (4, "remove x", True),
            (4, "dedupe", True), (4, "workspace app add x", True), (4, "add -- x", False), (4, "rebuild", False),
            (4, "workspaces focus", False), (4, "init", False), (4, "dlx x", False), (4, "set resolution a b", False),
            (3, "install", True), (3, "", True), (3, "add x", False),  # de la 3 solo se pudo leer install
            (2, "install", True), (2, "", True), (2, "add x", False), (2, "install -- x", False),
        ):
            with self.subTest(major=major, line=line):
                self.assertIs(expected, read_order(line.split(), major).can_add)

    def test_what_is_not_understood(self):
        for majors, line, odd in (
            ((0, 1), "add x --registry", "--registry"), ((0, 1), "add --cache-folder -D x", "--cache-folder"),
            (ANY, "--cwd", "--cwd"),
            (ANY, "add x --cwd a --cwd b", "--cwd"), (ANY, "--cwd= add x", "--cwd"), (ANY, "add - x", "-"),
            (NEWER, "dlx -p", "-p"), (ANY, "workspace x add y --cwd a", "--cwd"), (ANY, "workspace x --cwd a add y", "--cwd"),
            (NEWER, "workspaces foreach -A add y --cwd a", "--cwd"),
        ):
            self.refuses(majors, line, odd)

    def refuses(self, majors, line, odd):
        for major in majors:
            with self.subTest(line=line, major=major):
                found = read_order(line.split(), major)
                self.assertEqual(odd, found.odd)
                self.assertTrue(found.advice)

    def test_a_word_is_a_script_only_if_all_before_it_was_understood(self):
        """yarn busca la orden, o el nombre, más allá de una opción: lo que parece un script puede ser su valor."""
        for majors, line, odd in (
            # Donde va el nombre de un proyecto del área de trabajo. Ahí puede haber otro yarn
            (ANY, "workspace -- app add x", "--"), (ANY, "workspace --silent app add x", "--silent"),
            (ANY, "workspace -s app dev", "-s"), (ANY, "workspace --json app install", "--json"),
            ((0, 1), "workspace app --production add x", "--production"), (ANY, "workspace app --nueva x add y", "--nueva"),
            # Antes de la orden, una que se lleva un valor, o que yarn 1 no conoce y se come la palabra que sigue
            (NEWER, "-p x dlx y", "-p"), (NEWER, "--package x dlx y", "--package"), (NEWER, "-p x create y", "-p"),
            (NEWER, "--strategy highest dedupe", "--strategy"), (NEWER, "-s highest dedupe", "-s"),
            (NEWER, "workspace app -s highest dedupe", "-s"), (NEWER, "--install-if-needed pack", "--install-if-needed"),
            (NEWER, "-j 4 workspaces foreach -A add x", "-j"), (NEWER, "--from a workspaces foreach add x", "--from"),
            (NEWER, "--include a workspaces foreach -A add x", "--include"), (NEWER, "-n a init", "-n"),
            (ANY, "-2 init", "-2"), (ANY, "--nueva workspace x app add y", "--nueva"), (ANY, "--nueva dev", "--nueva"),
            ((0, 1), "--mode workspace x app add y", "--mode"), ((0, 1), "--immutable workspace x app add y", "--immutable"),
            # Después de «--» nada es una opción, y la orden sigue siendo la primera palabra
            (ANY, "-- packages/app add x", "--"), (NEWER, "packages/app -- add x", "--"), (ANY, "-- add x", "--"),
            (NEWER, "workspaces foreach -A -- -p x dlx y", "-p"),
            # Antes de un nombre
            (ANY, "create -- -- x", "--"), (ANY, "workspace app create -- -- x", "--"),
            (ANY, "create --nueva a x", "--nueva"), ((0, 1), "create -p x y", "-p"),
            ((0, 1), "global --nueva x add y", "--nueva"),
            ((0, 1), "create --package=x y", "--package"), ((0, 1), "create --emoji x", "--emoji"),
            ((0, 1), "global --no-time-gate x add y", "--no-time-gate"), ((0, 1), "--install=x init", "--install"),
            (NEWER, "dlx --nueva a x", "--nueva"), (NEWER, "workspaces foreach -A --nueva a add x", "--nueva"),
        ):
            self.refuses(majors, line, odd)

    def test_two_rare_things_at_once(self):
        """Una sola se entiende, y las dos juntas cambian cuál es la orden, el nombre o la carpeta."""
        for majors, line, odd in (
            # Después de «--», --help no pide la ayuda
            (NEWER, "-- dedupe --help", "--"), (NEWER, "-- add -h x", "--"), (NEWER, "packages/app -- add --help x", "--"),
            (NEWER, "-s highest --json dedupe", "-s"), (NEWER, "-s run --mode skip-build dedupe", "-s"),
            # Sin la carpeta, --production se llevaría la orden o el nombre, y --help pediría la ayuda
            ((0, 1), "--production --cwd x add y", "--cwd"), ((0, 1), "global --production --cwd x add y", "--cwd"),
            ((0, 1), "add --production --cwd x y", "--cwd"), ((0, 1), "install --cwd x --help", "--cwd"),
            # yarn 1 deja para `create` una sola palabra
            ((0, 1), "create --silent --json x", "--json"), ((0, 1), "create --json --production x", "--production"),
            ((0, 1), "create --package=x --production y", "--production"), ((0, 1), "create --package=x", "--package"),
            # Con un «--», yarn 1 lee como suyo lo que va antes, y el de la carpeta, lo que va después
            ((0, 1), "create x --cwd y --", "--cwd"), ((0, 1), "create x y --registry=z -- w", "--registry"),
            ((0, 1), "workspace app install -- --cwd x", "--"), ((0, 1), "workspace app add -h -- x", "--"),
            ((0, 1), "workspace app workspace b -- --production add x", "--production"),
            ((0, 1), "global -- add --json x", "--"), ((0, 1), "workspace app -h -s", "-h"),
            ((0, 1), "workspace app workspace --help -- b add x", "--"), ((0,), "init x -2 --cwd y", "--cwd"),
            # yarn 4 busca esa carpeta al final, sin mirar el «--»
            (NEWER, "add -- x --cwd y", "--cwd"), (NEWER, "add x -- --json --cwd y", "--cwd"),
            # yarn 1 agrega y, y los más nuevos crean «add»
            ((0,), "--production create add y", "--production"), ((0,), "--production add init -2", "--production"),
        ):
            self.refuses(majors, line, odd)
        self.orders(ANY, tuple((line, "", ()) for line in (
            "workspace app run dev -- --cwd x", "workspace app --help", "exec -- x --cwd y", "run add -- --cwd y",
            "--cwd x add --help", "--cwd x --help", "-s run build", "workspace app dev -- -h",
        )), "kind", "packages")
        self.orders(ANY, (("create x y -- --template z", CREATE, ("x",)), ("create x --cwd y", CREATE, ("x",)),
                          ("add x --cwd y", PROJECT, ("x",))), "kind", "packages")

    def test_folder_inside_a_workspace(self):
        """En yarn 2 o más nuevo, `yarn workspace app ../b add x` corre en b."""
        for line in ("workspace app ../b add x", "workspace app b/c", "workspace app ./b dev"):
            self.refuses(NEWER, line, line.split()[2])
        self.orders((1,), (("workspace app ../b add x", "", ()),), "kind", "packages")

    def test_yarn_1_splits_what_is_joined(self):
        """Para commander, --exact=x son --exact y el paquete x, y solo --help y -h piden la ayuda."""
        for line, odd in (
            ("add x --exact=y", "--exact"), ("add --dev=y", "--dev"), ("create --silent=y x", "--silent"),
            ("global --silent=add x", "--silent"), ("--help=x add y", "--help"), ("-hs add x", "-h"), ("-sh add x", "-h"),
            ("workspace app add --exact=y", "--exact"), ("install --frozen-lockfile=true", "--frozen-lockfile"),
        ):
            self.refuses((0, 1), line, odd)
        # Según la versión de commander, -PS es «-P S» o «-P -S»
        for majors, line, odd in (((0, 1), "upgrade -PS x@1", "-PS"), (NEWER, "dlx -qp x y", "-qp"),
                                  (NEWER, "workspaces foreach -Aj 4 add x", "-Aj"), ((0, 1), "upgrade -2S x@1", "-2S"),
                                  # Y separa también lo que sigue a una letra: -s=x son -s, -= y -x
                                  ((0, 1), "-s=x workspace app add y", "-s"), ((0, 1), "-s=x create y", "-s"),
                                  ((0, 1), "upgrade -LS=x y", "-LS"), ((0, 1), "upgrade -Ls=x y", "-L")):
            self.refuses(majors, line, odd)
        self.orders((0, 1), (
            ("add x --mode=skip-build", PROJECT, ("x",)), ("install --production=false", PROJECT, ()), ("-hs", PROJECT, ()),
            ("--mutex=file add x", PROJECT, ("x",)), ("upgrade --pattern=x", PROJECT, ()),
            ("upgrade -L2 x", PROJECT, ("x",)),
        ), "kind", "packages")
        for major in (0, 1):  # una palabra vacía no es una orden, y ahí -h no pide su ayuda
            self.assertEqual(PROJECT, read_order(["", "-h", "x"], major).kind)

    def test_the_usual_ways_say_nothing(self):
        """Las de la documentación de yarn, y las que se usan con sus opciones."""
        self.orders(ANY, tuple((line, "", ()) for line in (
            "-s dev", "--silent dev", "--silent run x --y", "run dev -- --port 3", "run --silent dev", "--cwd app dev",
            "--cwd=app run dev", "workspace app dev --watch", "workspace app run dev -- --port 3", "workspace app -s dev",
            "node --inspect x.js", "exec -- ls", "exec env", "run --inspect jest", "run --inspect-brk webpack",
            "dev -p 3 --host",
            "dev -- add x", "jest --watch=false", "--json info x", "--offline dev", "--registry https://a.example dev",
            "--registry=https://a.example dev", "test --coverage add", "config set registry https://a.example",
            "set version stable", "set version from sources", "why x", "npm audit --all", "npm publish --tag x",
            "plugin import typescript", "plugin import @yarnpkg/plugin-exec", "--verbose --non-interactive dev", "tsc -p a",
            "workspaces foreach --since run lint", "workspaces foreach -Rpt --from a run build", "bin", "cache clean",
            "workspaces foreach --all -pt npm publish --tolerate-republish", "workspaces run build -p 3", "info x versions",
        )), "kind", "packages")
        self.orders(ANY, (
            ("--frozen-lockfile --silent", PROJECT, ()), ("--production", PROJECT, ()), ("--production install", PROJECT, ()),
            ("--immutable --immutable-cache", PROJECT, ()), ("--silent --frozen-lockfile install", PROJECT, ()),
            ("install --production --ignore-optional", PROJECT, ()), ("--network-timeout 100000", PROJECT, ()),
            ("--mutex file add x", PROJECT, ("x",)), ("--json add x", PROJECT, ("x",)),
            ("--ignore-engines add x", PROJECT, ("x",)), ("--silent create vite", CREATE, ("vite",)),
            ("create react-app my-app --template typescript", CREATE, ("react-app",)),
        ), "kind", "packages")

    def test_yarn_that_is_made_of_what_someone_chose(self):
        """El número de --branch es un cambio que cualquiera le propone a yarn."""
        self.orders(NEWER, (
            ("set version from sources --branch 1211", PLUGIN, ("--branch 1211",)),
            ("set version from sources --branch=x", PLUGIN, ("--branch x",)),
            ("set version from sources --plugin ../a --plugin b", PLUGIN, ("--plugin ../a", "--plugin b")),
            ("plugin import from sources x --branch 1211", PLUGIN, ("--branch 1211",)),
            ("set version from sources --repository a --branch b --path c", PLUGIN, ("a", "./c", "--branch b")),
            ("set version from sources --no-minify -f --skip-plugins", "", ()), ("plugin import from sources x", "", ()),
        ), "kind", "packages")

    def test_spaces_around_an_order_of_global(self):
        """yarn 1 le quita al nombre los mismos espacios que JavaScript."""
        for space in "\t\n\v\f\r \u00a0\u1680\u2003\u2028\u2029\u202f\u205f\u3000\ufeff":
            for name in ("add" + space, space + "add", f"{space}_add{space}"):
                for major in (0, 1):
                    with self.subTest(name=name, major=major):
                        self.assertEqual((GLOBAL, ("x",)), read_order(["global", name, "x"], major)[::2][:2])
        for name in ("a\tdd", "add\u200b"):  # no es un espacio, o no está en una punta
            with self.subTest(name=name):
                self.assertEqual("", read_order(["global", name, "x"], 1).kind)

    def test_options_that_are_of_yarn(self):
        """Lo que sigue al nombre en `dlx` y `create` es de ese programa. En yarn 1, si más allá hay un «--», es de yarn."""
        self.orders(ANY, (
            ("create x app --use-yarnrc y --cwd z", ()), ("dev --use-yarnrc x", ()), ("--silent run dev --json", ("--silent",)),
            ("add x --use-yarnrc y -D", ("--use-yarnrc", "-D")), ("--cwd a add x --json", ("--cwd", "--json")),
            ("--json create x --json", ("--json",)), ("workspace app create x --use-yarnrc y", ()),
        ), "options")
        self.orders(NEWER, (("dlx x --cwd y", ()), ("dlx -q x --use-yarnrc y", ("-q",)), ("a/b add x", ())), "options")
        self.orders((1,), (("create x app --no-default-rc -- y", ("--no-default-rc",)),
                           ("create x app -- --no-default-rc", ())), "options")
        self.assertEqual(("--no-default-rc",), read_order("create x --no-default-rc -- y".split(), 0).options)

    def test_how_npm_writes_the_same(self):
        """Para yarn 2 o más nuevo, x@npm:^1 es el mismo x. Para el 1, y para npm, es otro paquete."""
        for text, old, newer, unknown in (
            ("x@npm:^1", ["x@npm:^1"], ["x@^1"], ["x@^1"]),
            ("@a/x@npm:1.0.0", ["@a/x@npm:1.0.0"], ["@a/x@1.0.0"], ["@a/x@1.0.0"]),
            ("x@npm:otro", ["x@npm:otro"], ["x@otro"], ["x@npm:otro", "x@otro"]),
            *((same, [same], [same], [same]) for same in (
                "x", "x@^1", "@a/x@next", "x@npm:otro@1", "x@npm:@b/otro@^2", "x@patch:x@npm%3A1#./a", "./x",
                "https://a.example/x")),
        ):
            with self.subTest(text=text):
                self.assertEqual((old, newer, newer, unknown), tuple(as_npm(text, major) for major in (1, 2, 4, 0)))

    def test_package_that_create_downloads(self):
        """yarn 1 se queda con lo que va antes de la segunda barra. Lo que no es un nombre hace fallar a los demás."""
        for text, old, newer in (
            ("x", ["create-x"], ["create-x"]), ("x@1", ["create-x@1"], ["create-x@1"]), ("@a", ["@a/create"], ["@a/create"]),
            ("@a@1", ["@a@1/create"], ["@a/create@1"]), ("@a/x@^2", ["@a/create-x@^2"], ["@a/create-x@^2"]),
            ("create-x", ["create-create-x"], ["create-x"]), ("create", ["create-create"], ["create"]),
            ("@a/create-x@1", ["@a/create-create-x@1"], ["@a/create-x@1"]), ("creator", ["create-creator"], ["create-creator"]),
            ("x/y", ["create-x"], []), ("x/", ["create-x"], []), ("@a/x/y", ["@a/create-x"], []), ("@a/", ["@a/create"], []),
            ("x@1/y", ["create-x@1"], ["create-x@1/y"]), ("./x", [], []), ("/x", [], []), ("@/x", [], []), ("@", [], []),
            ("x@https://a.example/y", ["create-x@https:"], ["create-x@https://a.example/y"]),
            ("https://a.example/x", ["create-https:"], []),
        ):
            with self.subTest(text=text):
                self.assertEqual((old, newer), (created(text, 1), created(text, 4)))
                self.assertEqual(list(dict.fromkeys(old + newer)), created(text, 0))

    def test_an_empty_word_is_not_a_package(self):
        self.assertEqual((), read_order(["add", ""], 4).packages)
        self.assertEqual(Order(kind=PROJECT, can_add=True, words=("",)), read_order([""], 4)._replace(command=""))

    def test_way_out_of_the_wait(self):
        for words, wanted in ((["add", "x", "--no-time-gate"], True), (["--no-time-gate"], True), (["add", "x"], False),
                              (["add", "x", "--no-time-gate=true"], False), (["add", "--", "--no-time-gate"], False),
                              (["dev", "--no-time-gate"], False)):
            for major in (0, 1, 4):
                with self.subTest(words=words, major=major):
                    self.assertEqual(read_order(words, major).skips_wait, wanted)


if __name__ == "__main__":
    unittest.main()
