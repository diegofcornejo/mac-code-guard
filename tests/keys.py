"""Corre un programa en una Terminal de verdad y aprieta teclas: keys.py TECLAS VECES ORDEN…

TECLAS son c, q y z: Ctrl-C, Ctrl-\\ y Ctrl-Z. Empieza cuando el programa crea ~/now, y las repite hasta VECES o hasta que
termina. Si Ctrl-Z lo detiene, sigue con fg. Imprime lo que diga y sale con su código. Si se quedó esperando, sale con 124 y
dice qué corría.

Como en Terminal.app, donde está login, el programa tiene un padre en su sesión. Sin él, macOS no le hace caso a Ctrl-Z."""
import contextlib
import fcntl
import os
import select
import subprocess
import sys
import termios
import time

LIMIT = 30
KEYS = {"c": b"\x03", "q": b"\x1c", "z": b"\x1a"}
STOPPED = 128 + 18
# Sin noflsh, cada tecla borra lo que la Terminal todavía no mostró. Las que llegan al final no cortan a quien la abrió.
LOGIN = 'trap : INT QUIT; /bin/zsh -f -i -c "$0" - "$@"; exit $?'
SHELL = f"""trap : INT QUIT; stty -echo noflsh; ulimit -t {LIMIT}
"$@"; code=$?
while (( code == {STOPPED} )); do fg > /dev/null; code=$?; done
exit $code"""


def show(terminal):
    """Lo que la Terminal tenga para mostrar. Falso si no hay nada."""
    if not select.select([terminal], [], [], 0.003)[0]:
        return False
    said = os.read(terminal, 4096).replace(b"\r\n", b"\n")
    sys.stdout.buffer.write(said)
    return bool(said)


def processes(name):
    found = subprocess.run(["/bin/ps", "-t", name, "-o", "pid=,ppid=,pgid=,stat=,comm="], stdout=subprocess.PIPE, text=True)
    return [line for line in found.stdout.splitlines() if line.split()[3][0] != "Z"]


def main(keys, times, *command):
    terminal, inside = os.openpty()
    name = os.path.basename(os.ttyname(inside))
    shell = subprocess.Popen(["/bin/sh", "-c", LOGIN, SHELL, *command], stdin=inside, stdout=inside, stderr=inside,
                             start_new_session=True, preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0))
    os.close(inside)
    mark, pressed, end = os.path.expanduser("~/now"), 0, time.time() + LIMIT
    while shell.poll() is None and time.time() < end:
        if not show(terminal) and pressed < int(times) and os.path.exists(mark):
            with contextlib.suppress(OSError):  # terminó, y la Terminal ya se cerró
                os.write(terminal, KEYS[keys[pressed % len(keys)]])
            pressed += 1
    code = 124 if shell.poll() is None else shell.returncode
    while show(terminal):
        pass
    if code == 124:
        print("Se quedó esperando:", *processes(name), sep="\n")
    end = time.time() + 5
    while (left := processes(name)) and time.time() < end:
        subprocess.run(["/bin/kill", "-KILL", *(line.split()[0] for line in left)], stderr=subprocess.DEVNULL)
        time.sleep(0.02)
    os.close(terminal)
    return code if code >= 0 else 128 - code


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
