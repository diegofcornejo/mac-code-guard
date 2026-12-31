"""Pruebas de src/npm-guard/npm-guard.zsh en una Terminal de verdad: lo que pasa con Ctrl-C, Ctrl-Z y Ctrl-\\ mientras
npm-guard trabaja. La revisión, su pregunta y el filtro de yarn 1 son los de verdad, sin red. Los gestores y lo que corre
después de yarn son simulados: anotan qué hacen, y esperan a que exista «sigue». Lo que corre los scripts es de verdad.

Un zsh que se congela gasta todo un procesador hasta que alguien lo termine. Por eso cada Terminal tiene un límite de tiempo de
procesador, que hereda todo lo que corre en ella, y al cerrarla se termina lo que haya quedado."""
import fcntl
import json
import os
import re
import resource
import select
import shutil
import signal
import subprocess
import tempfile
import termios
import time
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent / "src"
CTRL_C, CTRL_Z, CTRL_QUIT = b"\x03", b"\x1a", b"\x1c"
CPU_SECONDS, MAX_WAIT = 60, 10

NOTE = """import os, sys, time
home = os.environ["HOME"]
def note(text):
    with open(home + "/notas", "a") as file:
        file.write(text + "\\n")
def wait():
    end = time.time() + 20
    while not os.path.exists(home + "/sigue") and time.time() < end:
        time.sleep(0.02)
"""
REVIEWS = NOTE + """
import importlib.util, json
if {"--allowed", "--setup"} & {*sys.argv}:
    note("lee")
    wait()
    sys.exit(0)
if os.path.exists(home + "/confía"):
    print("lo visto")
    sys.exit(32)
if os.path.exists(home + "/filtra"):
    names = "\\t@a/x" * os.path.exists(home + "/privado")
    print("filter\\t7\\thttps://registry.yarnpkg.com\\t\\t" + names)
    sys.exit(96)
if os.path.exists(home + "/corre"):
    folder = json.dumps(home + "/p")
    print("scripts", "--folder", folder, "--order", "install", "--linked", "", "--yarn", "1.22", "--by", "", "--preinstall",
          sep="\\t")
    sys.exit(36)
spec = importlib.util.spec_from_file_location("npm_guard", os.path.dirname(__file__) + "/real.py")
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)
real = guard.ask
def ask(prompt):
    note("pregunta")
    answer = real(prompt)
    note(f"contesta {answer}")
    return answer
def download(url, *_):
    if "osv.dev" not in url or not os.path.exists(home + "/osv"):
        raise OSError("sin red")
    with open(home + "/osv", "rb") as file:
        return file.read()
guard.ask, guard.download = ask, download
sys.exit(guard.run(sys.argv[1:]))
"""
COMES_BACK = NOTE + """
if __name__ == "__main__":
    note("vuelve")
    wait()
    note("volvió")
else:  # la revisión usa otra parte
    from real_after import *
"""
FILTERS = NOTE + """
what = {"--explain": "explica", "--private": "busca"}.get(sys.argv[1], "abre")
note(what)
if os.path.exists(f"{home}/{what} lento"):
    wait()
if what == "busca":  # le preguntaría al registro
    sys.exit()
sys.path.insert(0, os.path.dirname(__file__))
from real_filter import main
sys.exit(main(sys.argv[1:]))
"""
# Un sh que espera a un programa no hace caso a Ctrl-C si ese programa terminó por su cuenta en ese momento. Con un `sleep` corto
# pasa 3 de cada 100 veces, y los gestores de verdad no son así.
HEARS = "trap 'trap - INT; kill -INT $$' INT\n"
ASKS = "#!/bin/sh\n" + HEARS + """\
asks() { echo "yarn recibe $(/usr/bin/curl -s -o /dev/null -w '%{http_code}' --noproxy '' "$YARN_REGISTRY/-/x")" >> ~/notas; }
asks
[ ! -e ~/falla ] || exit 3
while [ ! -e ~/sigue ]; do sleep 0.05; done
asks
exit 4
"""
QUESTION = re.compile(rb"\[s/(c/)?N\] |cancela\): ")
UNREAD = "npm-guard: no se pudo leer la respuesta, y eso cuenta como un no."
MALWARE = json.dumps({"results": [{"vulns": [{"id": "MAL-2025-1", "summary": "Malicious code in a"}]}]})
CODE = json.dumps({"scripts": {"postinstall": "node x.js"}})
LOCK = json.dumps({"lockfileVersion": 3, "packages": {"node_modules/a": {"version": "1.0.0"}}})


class Terminal:
    """Una Terminal con un zsh donde escribe una persona. Como en Terminal.app, donde está login, zsh tiene un padre en su misma
    sesión: sin él, macOS no le hace caso a Ctrl-Z en lo que corre en el grupo de zsh, y no se ve si algo se congela."""

    def __init__(self, home, env):
        def own():
            resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS))
            fcntl.ioctl(0, termios.TIOCSCTTY, 0)

        self.screen, inside = os.openpty()
        self.name = os.path.basename(os.ttyname(inside))
        self.said = self.whole = b""
        self.shell = subprocess.Popen(
            ["/bin/sh", "-c", "/bin/zsh -f -i -o no_zle; exit"],  # con zle se pierde lo que se escribe antes de tiempo
            stdin=inside, stdout=inside, stderr=inside, cwd=home, start_new_session=True, preexec_fn=own, env=env)
        os.close(inside)

    def type(self, text):
        os.write(self.screen, text if isinstance(text, bytes) else (text + "\n").encode())

    def until(self, is_done):
        """Espera hasta que `is_done` diga que sí. Falso si se pasa del límite."""
        end = time.time() + MAX_WAIT
        while time.time() < end:
            if select.select([self.screen], [], [], 0.02)[0]:
                text = os.read(self.screen, 4096)
                self.said += text
                self.whole += text
            if is_done():
                return True
        return False

    def answers(self, text, wanted):
        """Si al escribir eso la Terminal contesta `wanted`."""
        self.said = b""
        self.type(text)
        return self.until(lambda: wanted.encode() in self.said)

    def processes(self):
        """Lo que corre en ella: número, estado y programa."""
        found = subprocess.run(["/bin/ps", "-t", self.name, "-o", "pid=,stat=,comm="], stdout=subprocess.PIPE, text=True)
        return [line.split(None, 2) for line in found.stdout.splitlines()]

    def close(self):
        end = time.time() + MAX_WAIT
        while time.time() < end:
            left = [pid for pid, state, _ in self.processes() if state[0] != "Z"]
            if not left:
                break
            subprocess.run(["/bin/kill", "-KILL", *left], stderr=subprocess.DEVNULL)
            time.sleep(0.02)
        os.close(self.screen)
        self.shell.wait()


class KeysTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.env = {"HOME": str(self.home), "PATH": f"{self.home}/bin:/usr/bin:/bin", "TERM": "dumb"}
        guard = self.home / "guard"
        shutil.copytree(SOURCE, guard)
        for name, real in (("npm-guard", "real"), ("yarn_after", "real_after"), ("filter", "real_filter")):
            (guard / f"npm-guard/{name}.py").rename(guard / f"npm-guard/{real}.py")
        self.write("guard/npm-guard/npm-guard.py", REVIEWS)
        self.write("guard/npm-guard/yarn_after.py", COMES_BACK)
        self.write("guard/npm-guard/filter.py", FILTERS)
        self.write("guard/etc/python", "/usr/bin/python3")
        self.write("p/package.json", "{}")
        self.write("p/x.tgz", "x")
        for name in ("npm", "npx", "yarn"):
            self.write(f"bin/{name}", f'#!/bin/sh\necho "corre {name} $*" >> "$HOME/notas"\necho 11.19.0\n').chmod(0o755)

    def write(self, name, text):
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def open(self, before=":"):
        """Una Terminal nueva en el proyecto, que ya cargó la protección. `before` corre antes de cargarla."""
        for name in ("notas", "sigue"):
            (self.home / name).unlink(missing_ok=True)
        self.temporal = Path(tempfile.mkdtemp(dir=self.home))
        terminal = Terminal(self.home, {**self.env, "TMPDIR": str(self.temporal)})
        self.addCleanup(terminal.close)
        self.write("inicio.zsh", f"PS1=\n{before}\nsource ~/guard/shell.zsh\ncd p\n")
        self.assertTrue(terminal.answers("source ./inicio.zsh; echo l''isto", "listo"))
        return terminal

    def notes(self):
        path = self.home / "notas"
        return path.read_text().splitlines() if path.exists() else []

    def order(self, terminal, line, note):
        """Escribe una orden, y espera a que algo anote eso."""
        terminal.type(line)
        self.assertTrue(terminal.until(lambda: note in self.notes()), (self.notes(), terminal.said))

    def ask(self, terminal, line):
        """Escribe una orden, y espera a que salga la pregunta."""
        terminal.said = b""
        terminal.type(line)
        self.assertTrue(terminal.until(lambda: QUESTION.search(terminal.said)), (self.notes(), terminal.said))

    def press(self, terminal, *keys):
        for key in keys:
            terminal.type(key)
            time.sleep(0.3)  # lo que tarda en llegarles a todos

    def assert_free(self, terminal):
        """La Terminal contesta, y no queda nada corriendo ni detenido en ella, ni un archivo temporal."""
        self.assertTrue(terminal.answers("echo f''in", "fin"), (terminal.said, terminal.processes()))
        own = ["/bin/sh", "/bin/zsh"]  # lo que corre con & puede tardar un poco más en salir
        self.assertTrue(terminal.until(lambda: [name for *_, name in terminal.processes()] == own), terminal.processes())
        self.assertTrue(terminal.until(lambda: not [*self.temporal.iterdir()]), [*self.temporal.rglob("*")])

    def test_coming_back_after_yarn(self):
        """La orden de la persona ya terminó: con Python ya corriendo, ninguna tecla la congela ni la cambia, y la Terminal
        queda como estaba."""
        own = "trap 'echo suya' INT; TRAPQUIT() { echo suya }"
        self.write("confía", "")
        for keys in ((), (CTRL_C,), (CTRL_Z,), (CTRL_Z, CTRL_Z, CTRL_C), (CTRL_QUIT,)):
            for before in (":", own):
                with self.subTest(keys=keys, before=before):
                    terminal = self.open(before)
                    self.order(terminal, "yarn add a", "vuelve")
                    self.press(terminal, *keys)
                    self.write("sigue", "")
                    self.assertTrue(terminal.answers("echo c''odigo $?", "codigo 0"), (terminal.said, terminal.processes()))
                    self.assertEqual(self.notes(), ["corre yarn add a", "vuelve", "volvió"])
                    self.assertTrue(terminal.answers("trap; [[ -o monitor ]] && echo f''in", "fin"))
                    self.assertEqual([terminal.said.count(name) for name in (b" INT", b"TRAPQUIT")], [before == own] * 2)
                    self.assertTrue(terminal.answers("kill -QUIT $$; echo v''ive", "vive"))
                    self.assert_free(terminal)

    def with_filter(self, line, note, keys, *files):
        """Las notas y el código de esa orden de yarn 1, si esas teclas llegan cuando algo anota `note`."""
        for name in ("falla", "privado", "abre lento", "busca lento", "explica lento"):
            (self.home / name).unlink(missing_ok=True)
        for name in ("filtra", *files):
            self.write(name, "")
        self.write("bin/yarn", ASKS).chmod(0o755)
        terminal = self.open()
        self.order(terminal, line, note)
        self.press(terminal, *keys)
        self.write("sigue", "")
        self.assertTrue(terminal.answers("echo c''odigo $?.", "codigo "), (terminal.said, terminal.processes()))
        self.assertTrue(terminal.until(lambda: re.search(rb"codigo \d+\.", terminal.said)))
        code = int(re.search(rb"codigo (\d+)\.", terminal.said)[1])
        self.assert_free(terminal)  # tampoco queda el filtro
        return self.notes(), code

    def test_filter_of_yarn_1(self):
        """Mientras el filtro abre, mientras yarn corre y mientras se explica por qué falló. Con fg, el filtro sigue ahí."""
        opened, whole = ["abre", "yarn recibe 400"], ["abre", "yarn recibe 400", "yarn recibe 400", "explica"]
        failed = [*opened, "explica"]
        for note, keys, files, wanted in (
            ("abre", (CTRL_C,), ["abre lento"], (["abre"], 130)), ("abre", (CTRL_Z,), ["abre lento"], (whole, 4)),
            ("abre", (CTRL_QUIT,), ["abre lento"], (whole, 4)), (opened[1], (), [], (whole, 4)),
            (opened[1], (CTRL_C,), [], (opened, 130)), (opened[1], (CTRL_QUIT,), [], (opened, 131)),
            (opened[1], (CTRL_Z, b"fg\n"), [], (whole[:-1], 0)),  # zsh ya no sabe con qué código terminó
            (opened[1], (CTRL_Z, CTRL_C, b":\n", b"fg\n"), [], (whole[:-1], 0)),
            (opened[1], (CTRL_Z, b"fg\n", CTRL_C), [], (opened, 130)), (opened[1], (CTRL_Z, b"kill %1\n"), [], (opened, 0)),
            ("explica", (CTRL_C,), ["falla", "explica lento"], (failed, 130)),
            ("explica", (CTRL_Z, b"fg\n"), ["falla", "explica lento"], (failed, 0)),
            ("explica", (CTRL_QUIT,), ["falla", "explica lento"], (failed, 131)),
        ):
            with self.subTest(note=note, keys=keys):
                self.assertEqual(self.with_filter("yarn add a", note, keys, *files), wanted)

    def test_filter_that_looks_for_private_packages(self):
        """Puede tardar unos segundos, y la orden ya terminó."""
        files, wanted = ("falla", "privado", "busca lento"), ["abre", "yarn recibe 400", "busca"]
        for keys, code in (((), 3), ((CTRL_C,), 130), ((CTRL_QUIT,), 131), ((CTRL_Z, b"fg\n"), 0)):
            with self.subTest(keys=keys):
                self.assertEqual(self.with_filter("yarn add a", "busca", keys, *files), (wanted, code))
        for line, back in (("yarn add a | cat", [b"fg\n"]), ("( yarn add a; true )", [b"fg\n"]), ("echo $(yarn add a)", [])):
            for keys in ((CTRL_C,), (CTRL_Z, *back)):
                with self.subTest(line=line, keys=keys):
                    self.assertEqual(self.with_filter(line, "busca", keys, *files)[0], wanted)

    def test_filter_of_yarn_1_inside_something_else(self):
        """Ctrl-Z mientras yarn corre no se prueba: ahí zsh se congela a veces con cualquier programa."""
        opened, whole = ["abre", "yarn recibe 400"], ["abre", "yarn recibe 400", "yarn recibe 400", "explica"]
        for line, back in (("yarn add a | cat", [b"fg\n"]), ("( yarn add a; true )", [b"fg\n"]), ("echo $(yarn add a)", [])):
            for note, keys, files, wanted in (
                ("abre", (CTRL_Z, *back), ["abre lento"], whole), ("abre", (CTRL_C,), ["abre lento"], opened[:1]),
                ("abre", (CTRL_QUIT,), ["abre lento"], opened[:1]),
                (opened[1], (), [], whole), (opened[1], (CTRL_C,), [], opened),
            ):
                with self.subTest(line=line, note=note, keys=keys):
                    self.assertEqual(self.with_filter(line, note, keys, *files)[0], wanted)
        self.assertEqual(self.with_filter("yarn add a &", opened[1], (CTRL_C, CTRL_Z, b":\n"))[0], whole)

    def with_scripts(self, stage, keys):
        """Las notas, el código y lo que se dice, si esas teclas llegan mientras corre eso."""
        for name, text in (
            ("corre", ""), ("espera", stage), ("p/node_modules/.yarn-integrity", "{}"),  # yarn 1 lo deja siempre
            ("bin/yarn", '#!/bin/sh\nexec /bin/sh ~/paso.sh yarn\n'),
            ("bin/node", '#!/bin/sh\necho "$0"\n'), ("p/package.json", json.dumps({"scripts": {
                one: f"/bin/sh ~/paso.sh {one}" for one in ("preinstall", "install", "postinstall")}})),
            ("paso.sh", HEARS + 'echo "$1" >> ~/notas\n[ "$(cat ~/espera)" = "$1" ] || exit 0\n'
                        'while [ ! -e ~/sigue ]; do sleep 0.05; done\necho "terminó $1" >> ~/notas\n'),
        ):
            self.write(name, text).chmod(0o755)
        terminal = self.open()
        self.order(terminal, "yarn", stage)
        self.press(terminal, *keys)
        self.write("sigue", "")
        self.assertTrue(terminal.answers("echo c''odigo $?.", "codigo "), (terminal.said, terminal.processes()))
        self.assertTrue(terminal.until(lambda: re.search(rb"codigo \d+\.", terminal.said)))
        code = int(re.search(rb"codigo (\d+)\.", terminal.said)[1])
        self.assert_free(terminal)
        said = re.findall(r"npm-guard: (?!corre)([^\r\x1b]*)", terminal.whole.decode())
        return self.notes(), code, " ".join(said)

    def test_scripts_of_yarn_1(self):
        """Una tecla que detiene uno detiene lo que sigue. Con Ctrl-Z y fg, zsh no sabe cómo terminó, y se dice."""
        every = ["preinstall", "yarn", "install", "postinstall"]
        until = ("se detuvo antes de terminar, y puede faltar algún script de instalación. "
                 "Para correr los que falten: yarn install")
        nothing = "se detuvo antes de terminar, y no se instaló nada."
        back = (CTRL_Z, b"fg\n")
        for stage, keys, code, last, said in (
            ("preinstall", (), 0, "postinstall", ""), ("preinstall", (CTRL_C,), 130, "", nothing),
            ("preinstall", (CTRL_QUIT,), 131, "", nothing),
            ("preinstall", back, 0, "preinstall", "el script «preinstall» se detuvo, y no se sabe cómo terminó, así que yarn "
                                                  "no corrió. Repite la orden."),
            ("yarn", (CTRL_C,), 130, "", ""),
            ("yarn", back, 0, "yarn", "yarn se detuvo, y no se sabe cómo terminó, así que no corrió ningún script de "
                                      "instalación. Para correr los que falten: yarn install"),
            ("install", (CTRL_C,), 130, "", until), ("install", back, 0, "postinstall", ""),
        ):
            with self.subTest(stage=stage, keys=keys):
                place = every.index(stage) + 1
                wanted = every[:place] + ([f"terminó {stage}", *every[place:every.index(last) + 1]] if last else [])
                self.assertEqual(self.with_scripts(stage, keys), (wanted, code, said))

    def test_filter_when_the_terminal_closes(self):
        """Mientras el filtro abre, y con yarn corriendo o detenido, no queda nada."""
        for note, keys in (("yarn recibe 400", ()), ("yarn recibe 400", (CTRL_Z,)), ("abre", ())):
            with self.subTest(note=note, keys=keys):
                for name in ("filtra", *["abre lento"] * (note == "abre")):
                    self.write(name, "")
                self.write("bin/yarn", ASKS).chmod(0o755)
                terminal = self.open()
                self.order(terminal, "yarn add a", note)
                self.press(terminal, *keys)
                pids = [pid for pid, *_ in terminal.processes()]
                self.assertGreater(len(pids), 2)
                os.close(terminal.screen)
                terminal.screen = os.open("/dev/null", os.O_RDONLY)
                self.write("sigue", "")
                end = time.time() + MAX_WAIT
                while left := [*self.alive(pids), *self.temporal.iterdir()]:
                    self.assertLess(time.time(), end, left)
                    time.sleep(0.05)

    def test_order_that_is_cancelled_while_the_filter_opens(self):
        """Un agente la cancela con TERM a todo lo que ella abrió. Tampoco queda nada."""
        for name in ("filtra", "abre lento"):
            self.write(name, "")
        for line in ("yarn add a; true", "yarn add a | cat; true"):
            with self.subTest(line=line):
                (self.home / "notas").unlink(missing_ok=True)
                temporal = Path(tempfile.mkdtemp(dir=self.home))
                launched = subprocess.Popen(
                    ["/bin/zsh", "-f", "-c", f"source ~/guard/shell.zsh; cd ~/p; {line}"], start_new_session=True,
                    env={**self.env, "TMPDIR": str(temporal)}, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL)
                end = time.time() + MAX_WAIT
                while "abre" not in self.notes():
                    self.assertLess(time.time(), end)
                    time.sleep(0.02)
                self.assertTrue([*temporal.iterdir()])
                os.killpg(launched.pid, signal.SIGTERM)
                launched.wait(MAX_WAIT)
                while left := [*temporal.rglob("*"), *self.in_group(launched.pid)]:
                    self.assertLess(time.time(), end, left)
                    time.sleep(0.05)

    @staticmethod
    def in_group(number):
        found = subprocess.run(["/bin/ps", "-axo", "pgid=,stat=,command="], stdout=subprocess.PIPE, text=True)
        lines = [line.split(None, 2) for line in found.stdout.splitlines()]
        return [line for line in lines if line[0] == str(number) and line[1][0] != "Z"]

    @staticmethod
    def alive(pids):
        found = subprocess.run(["/bin/ps", "-p", ",".join(pids), "-o", "stat=,command="], stdout=subprocess.PIPE, text=True)
        return [line for line in found.stdout.splitlines() if line[0] != "Z"]

    def test_question(self):
        """Ninguna tecla congela la pregunta, y sin la respuesta no se instala nada. La de yarn no se detiene con Ctrl-Z."""
        for line, keys in (*((line, keys) for line in ("yarn add ./x.tgz", "npm i ./x.tgz", "mcg npm-guard confiar")
                             for keys in ((CTRL_C,), (CTRL_QUIT,))),
                           ("yarn add ./x.tgz", (CTRL_Z, b"n\n")), ("npm i ./x.tgz", (CTRL_Z, b"fg\n", b"n\n")),
                           ("mcg npm-guard confiar", (CTRL_Z, b"fg\n", b"n\n"))):
            with self.subTest(line=line, keys=keys):
                terminal = self.open()
                self.ask(terminal, line)
                self.press(terminal, *keys)
                self.assert_free(terminal)
                self.assertEqual(self.notes(), ["pregunta", "contesta n"][:1 + (keys[0] == CTRL_Z)])

    def test_orders_of_the_person(self):
        """Lo que lee npm-guard en `permitir` y en `estado` no se detiene con Ctrl-Z."""
        def wrote_npmrc(test):
            test.assertEqual((test.home / ".npmrc").read_text("utf-8"), "allow-scripts=a\n")

        for line, ended in (("mcg npm-guard permitir a", wrote_npmrc),
                            ("mcg npm-guard estado", lambda test: test.assertIn("corre npm --version", test.notes()))):
            with self.subTest(line=line):
                terminal = self.open()
                self.order(terminal, line, "lee")
                self.press(terminal, CTRL_Z)
                self.write("sigue", "")
                self.assert_free(terminal)
                ended(self)

    def assert_not_read(self, line):
        """La Terminal no deja leer la respuesta. Es un «no», y se dice."""
        with self.subTest(line=line):
            terminal = self.open()
            self.ask(terminal, line)
            self.press(terminal, *(() if line[-1] == "&" else (CTRL_Z, b"fg\n")))
            self.assertTrue(terminal.until(lambda: UNREAD.encode() in terminal.said), (self.notes(), terminal.said))
            self.assert_free(terminal)
            self.assertEqual(self.notes(), ["pregunta", "contesta "])

    def without_terminal(self, line):
        """Lo que dice esa orden cuando la corre un agente, y si llegó a correr el gestor."""
        (self.home / "notas").unlink(missing_ok=True)
        done = subprocess.run(
            ["/bin/zsh", "-f", "-c", f"source ~/guard/shell.zsh; cd ~/p; {line}"], env=self.env, start_new_session=True,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
        notes = self.notes()
        self.assertEqual(notes[:2], ["pregunta", "contesta None"], done.stdout)
        return done.stdout, notes[2:]

    def test_answer_that_cannot_be_read(self):
        for line in ("npm i ./x.tgz &", "yarn add ./x.tgz &", "npm i ./x.tgz | cat", "yarn add ./x.tgz | cat",
                     "( yarn add ./x.tgz; true )", "npx x &", "mcg npm-guard confiar &",
                     "yarn plugin import https://h.example/x.js &"):
            self.assert_not_read(line)
        self.write("p/package.json", CODE)
        for line in ("npm i &", "yarn install &"):
            self.assert_not_read(line)
        self.write("osv", MALWARE)
        self.write("p/package-lock.json", LOCK)
        self.assert_not_read("npm i &")

    def test_without_a_terminal(self):
        """Un agente sigue si solo hay avisos. Con algo grave, o en un proyecto que nadie aprobó, no."""
        for line in ("npm i ./x.tgz", "npm i ./x.tgz & wait", "yarn add ./x.tgz | cat", "npx x"):
            with self.subTest(line=line):
                said, ran = self.without_terminal(line)
                self.assertIn("no se pudo preguntar (no hay terminal interactiva), así que la orden continúa", said)
                self.assertEqual(ran, ["corre " + line.partition(" |")[0].partition(" &")[0]])
        said, ran = self.without_terminal("yarn plugin import https://h.example/x.js")
        self.assertEqual(("bloqueado: corre un programa que no se puede revisar" in said, ran), (True, []))
        self.write("p/package.json", CODE)
        said, ran = self.without_terminal("npm i")
        self.assertEqual(("falta que una persona lo apruebe" in said, ran), (True, []))
        self.write("osv", MALWARE)
        self.write("p/package-lock.json", LOCK)
        said, ran = self.without_terminal("npm i")
        self.assertEqual(("bloqueado: trae malware conocido" in said, ran), (True, []))

    def test_coming_back_inside_something_else(self):
        """Lo que se detiene sigue con fg."""
        self.write("confía", "")
        for line in ("yarn add a | cat", "( yarn add a; true )"):
            with self.subTest(line=line):
                terminal = self.open()
                self.order(terminal, line, "vuelve")
                self.press(terminal, CTRL_Z, b"fg\n")
                self.write("sigue", "")
                self.assert_free(terminal)
                self.assertEqual(self.notes(), ["corre yarn add a", "vuelve", "volvió"])

    def test_suspended_while_it_looks_for_another_yarn(self):
        """Al volver con fg, zsh no sabe con qué código terminó lo que se detuvo. Eso no es «no hay otro yarn»."""
        slow = """zmodload zsh/zselect
zmodload() {
  builtin zmodload "$@"
  [[ $1 == zsh/system ]] || return 0
  echo mira >> ~/notas
  while [[ ! -e ~/sigue ]]; do zselect -t 2; done
  true
}"""
        self.write("p/.yarnrc.yml", "yarnPath: ./y.js\n")
        self.write("p/y.js", "")
        for keys in ((), (CTRL_Z, b"fg\n")):
            with self.subTest(keys=keys):
                terminal = self.open(slow)
                self.order(terminal, "yarn dev", "mira")
                self.press(terminal, *keys)
                self.write("sigue", "")
                self.assertTrue(terminal.until(lambda: "pregunta" in self.notes()), self.notes())
                self.press(terminal, b"n\n")
                self.assert_free(terminal)
                self.assertEqual(self.notes(), ["mira", "pregunta", "contesta n"])


if __name__ == "__main__":
    unittest.main()
