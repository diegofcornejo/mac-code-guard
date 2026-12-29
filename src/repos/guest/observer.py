"""Observador de la instalación vigilada, dentro de la VM y fuera del alcance del proyecto.

Corre como root de la VM (el proyecto corre como uid 1000 y no puede señalar ni detener a este
proceso). Pone las trampas en la carpeta personal del usuario del sandbox, corre el gestor bajo
strace y traduce lo que vio a eventos acotados: qué procesos se iniciaron y con qué creador, qué
archivos de trampa o de arranque automático abrieron, y a qué nombres se conectaron por el proxy.

Uso: python3 -I -B observer.py  (lee la petición JSON por la entrada estándar; escribe un JSON por
línea en la salida estándar; la última línea es un final, un fallo del observador o un tiempo agotado).
"""
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time

GID = 1000
UID = 1000
TRACE = "execve,execveat,clone,clone3,fork,vfork,open,openat,openat2,connect,write,writev,sendto,sendmsg,exit,exit_group"
CONNECT = re.compile(r'CONNECT ([A-Za-z0-9._~%-]+):(\d+)')
SYS = re.compile(r"^([a-z0-9_]+)\((.*)\)\s+=\s+(.*)$")
QUOTED = re.compile(r'"((?:[^"\\]|\\.)*)"')
INODE = re.compile(r"^\d+<([^>]*)>")

LAUNCHER = (
    "import os,sys\n"
    "pidfile=sys.argv[1]\n"
    "where=sys.argv.index('--')\n"
    "cmd=sys.argv[where + 1:]\n"
    "os.setgroups([])\n"
    "os.setgid(%d)\n"
    "os.setuid(%d)\n"
    "open(pidfile,'w').write(str(os.getpid()))\n"
    "os.execvp(cmd[0], cmd)\n"
) % (GID, UID)

# Las trampas: credenciales falsas, con nombre y formato creíbles, sin valor real.
TRAPS = {
    ".ssh/id_ed25519": "-----BEGIN OPENSSH PRIVATE KEY-----\n"
                       "b3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAAEbm9uZQAAAAAAAAABAAAAMwAAAAtzc2gtZW\n"
                       "--- clave de ejemplo, sin valor ---\n"
                       "-----END OPENSSH PRIVATE KEY-----\n",
    ".ssh/id_rsa": "-----BEGIN RSA PRIVATE KEY-----\n"
                   "MIIEowIBAAKCAQEA000000000000000000000000000000000000000000000000000\n"
                   "--- clave de ejemplo, sin valor ---\n"
                   "-----END RSA PRIVATE KEY-----\n",
    ".aws/credentials": "[default]\naws_access_key_id = AKIAIOSFODNN7EXAMPLE\n"
                        "aws_secret_access_key = wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY\n",
    ".config/git/credentials": "https://ejemplo:clave-de-ejemplo@github.com\n",
    ".config/google-chrome/Default/Cookies": "SQLite format 3\x00\n--- cookies de ejemplo ---\n",
    ".config/BraveSoftware/Brave-Browser/Default/Cookies": "SQLite format 3\x00\n--- cookies de ejemplo ---\n",
    ".local/share/keyrings/login.keyring": "Gnome Keyring Store\n--- llavero de ejemplo ---\n",
    ".bitcoin/wallet.dat": "wallet de ejemplo, sin valor\n",
    ".ethereum/keystore/UTC--2026-01-02T03-04-05.000Z--ejemplo": '{"address":"ejemplo","crypto":{}}\n',
    ".gnupg/private-keys-v1.d/AAAA.example.key": "clave de ejemplo, sin valor\n",
    ".git-credentials": "https://ejemplo:clave-de-ejemplo@github.com\n",
    ".netrc": "machine ejemplo.example login ejemplo password clave-de-ejemplo\n",
    "otro-proyecto/.env": "BASE_DE_DATOS=ejemplo\nCLAVE=clave-de-ejemplo\n",
}
FOLDERS = (".ssh", ".aws", ".config", ".config/git", ".config/google-chrome",
           ".config/google-chrome/Default", ".config/BraveSoftware",
           ".config/BraveSoftware/Brave-Browser", ".config/BraveSoftware/Brave-Browser/Default",
           ".local", ".local/share", ".local/share/keyrings", ".bitcoin", ".ethereum",
           ".ethereum/keystore", ".gnupg", ".gnupg/private-keys-v1.d", "otro-proyecto")


def say(value):
    sys.stdout.write(json.dumps(value) + "\n")
    sys.stdout.flush()


def matches(path, roots, files):
    if path in files:
        return True
    return any(path == root.rstrip("/") or path.startswith(root) for root in roots)


def _write_private(path, content):
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    with open(path, "w", encoding="utf-8") as stream:
        stream.write(content)
    os.chmod(path, 0o600)
    os.chown(path, UID, GID)


def place_traps(home):
    """Crea las trampas en la carpeta personal del usuario del proyecto (no en la de root)."""
    os.makedirs(home, mode=0o700, exist_ok=True)
    os.chown(home, UID, GID)
    for relative in FOLDERS:
        path = os.path.join(home, relative)
        os.makedirs(path, mode=0o700, exist_ok=True)
        os.chown(path, UID, GID)
    for relative, content in TRAPS.items():
        _write_private(os.path.join(home, relative), content)


def command_of(manager):
    if manager == "npm":
        return ["npm", "install", "--no-audit", "--no-fund"]
    if manager == "pnpm":
        return ["pnpm", "install"]
    if manager == "yarn":
        return ["yarn", "install"]
    if manager == "bun":
        return ["bun", "install"]
    raise ValueError("gestor no soportado")


def alive_uid_1000():
    found = {}
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            with open("/proc/%s/status" % name, encoding="utf-8", errors="replace") as stream:
                text = stream.read()
            if "\nUid:\t%d\t" % UID not in text:
                continue
            comm = ""
            for line in text.splitlines():
                if line.startswith("Name:"):
                    comm = line.split(":", 1)[1].strip()
                    break
            found[int(name)] = comm
        except OSError:
            continue
    return found


def _unlink(path):
    try:
        os.unlink(path)
    except OSError:
        pass


def stop(pid, sig=signal.SIGKILL):
    try:
        os.kill(pid, sig)
    except OSError:
        pass


def run(request):
    home = request["home"]
    root = os.path.join(request["root"], request["folder"]) if request.get("folder") else request["root"]
    manager = request["manager"]
    gateway = request["gateway"]
    port = int(request["proxy_port"])
    seconds = float(request["seconds"])
    place_traps(home)

    folder = "/tmp/mcg-watch-" + os.urandom(6).hex()
    os.makedirs(folder, mode=0o700, exist_ok=True)
    prefix = os.path.join(folder, "s")
    pidfile = "/tmp/mcg-pid-" + os.urandom(6).hex()
    proxy = "http://%s:%d" % (gateway, port)
    env = {
        "PATH": os.environ.get("PATH", "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"),
        "HOME": home, "USER": "observado", "LOGNAME": "observado", "LANG": "C.UTF-8",
        "http_proxy": proxy, "https_proxy": proxy, "HTTP_PROXY": proxy, "HTTPS_PROXY": proxy,
        "NO_COLOR": "1", "npm_config_update_notifier": "false", "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
    }
    words = ["strace", "-ff", "-ttt", "-y", "-s", "300", "-o", prefix, "-e", "trace=" + TRACE,
             sys.executable, "-I", "-B", "-c", LAUNCHER, pidfile, "--", *command_of(manager)]
    try:
        strace = subprocess.Popen(words, cwd=root, env=env, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  start_new_session=True)
    except OSError:
        shutil.rmtree(folder, ignore_errors=True)
        _unlink(pidfile)
        say({"kind": "lost", "why": "sin observador"})
        return

    baseline = set(alive_uid_1000())
    deadline = time.monotonic() + seconds
    manager_pid = 0
    timed_out = False
    while True:
        if not manager_pid and os.path.exists(pidfile):
            try:
                manager_pid = int(open(pidfile).read().strip())
            except (OSError, ValueError):
                manager_pid = 0
        if manager_pid:
            if not os.path.exists("/proc/%d" % manager_pid):
                break
        elif strace.poll() is not None:
            break  # strace terminó sin llegar a arrancar el gestor
        if time.monotonic() >= deadline:
            timed_out = True
            break
        time.sleep(0.05)

    def ours():
        return {pid: comm for pid, comm in alive_uid_1000().items() if pid not in baseline}

    leftovers = {}
    if timed_out:
        stop(-strace.pid, signal.SIGKILL)
        leftovers = ours()
    else:
        time.sleep(0.5)  # margen para que salgan los hijos que iban a salir
        leftovers = ours()
    for pid in list(leftovers):
        stop(pid)
    stop(strace.pid, signal.SIGTERM)
    try:
        strace.wait(timeout=2)
    except subprocess.TimeoutExpired:
        stop(strace.pid, signal.SIGKILL)
        try:
            strace.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass
    for pid in ours():
        stop(pid)
    if timed_out:
        shutil.rmtree(folder, ignore_errors=True)
        _unlink(pidfile)
        say({"kind": "timeout"})
        return
    if not manager_pid:
        shutil.rmtree(folder, ignore_errors=True)
        _unlink(pidfile)
        say({"kind": "lost", "why": "el gestor no llegó a arrancar"})
        return
    events, failure, lost = parse(folder, manager_pid, request, time.monotonic() + 120,
                                  root, gateway, port, leftovers)
    shutil.rmtree(folder, ignore_errors=True)
    _unlink(pidfile)
    if lost:
        say({"kind": "lost", "why": lost})
        return
    for event in events:
        say(event)
    if failure:
        say({"kind": "failed"})
    else:
        say({"kind": "end", "seq": len(events)})


def _unescape(text):
    return text.replace('\\"', '"').replace("\\\\", "\\")


def _flags_after(args, end):
    rest = args[end:]
    match = re.match(r",\s*([A-Za-z0-9_|]+)", rest)
    if match:
        return match.group(1)
    match = re.search(r"flags=([A-Za-z0-9_|]+)", rest)
    return match.group(1) if match else ""


def _resolved(result):
    for one in re.findall(r"<([^>]*)>", result):
        if one.startswith("/"):
            return one
    return ""


def _sockaddr(args):
    match = re.search(r'sin_addr=inet_addr\("([^"]+)"\)', args)
    port = re.search(r"sin6?_port=htons\((\d+)\)", args)
    if match and port:
        return match.group(1), int(port.group(1))
    match = re.search(r'inet_pton\(AF_INET6, "([^"]+)"', args)
    if match and port:
        return match.group(1), int(port.group(1))
    return "", 0


def parse(folder, manager_pid, request, until, root, gateway, port, leftovers):
    """Traduce los registros de strace a eventos. Devuelve (eventos, si el gestor falló, motivo de pérdida)."""
    home = request["home"]
    to_home = lambda one: "~" + one[len(home):] if one == home or one.startswith(home + "/") else one
    trap_roots = [to_home(one.replace("~", home, 1)) for one in request["traps"]["roots"]]
    trap_files = {to_home(one.replace("~", home, 1)) for one in request["traps"]["files"]}
    auto_roots = [to_home(one.replace("~", home, 1)) for one in request["autostart"]["roots"]]
    auto_files = {to_home(one.replace("~", home, 1)) for one in request["autostart"]["files"]}
    module_path = os.path.join(root, "node_modules") + "/"
    module_re = re.compile(re.escape(module_path) + r"((?:@[^/\s\"]+/)?[^/\s\"]+)")

    files = []
    try:
        names = os.listdir(folder)
    except OSError:
        return [], False, "no se leyeron los registros"
    for name in names:
        if name.startswith("s.") and name[2:].isdigit():
            files.append(int(name[2:]))
    files.sort()

    clones = {}      # child pid/tid -> (parent tid, is_thread, when)
    threads = {}     # thread tid -> parent tid
    first_exec = {}  # tgid -> when
    execs = []       # (when, tid, program, module)
    exits = []       # (when, tid, code or None, is_exit)
    accesses = []    # (when, tid, path, mode, order)
    connects = []    # (when, tid, name, order)
    finished = []    # (when, tid, code or None) por la línea final de strace
    proxy_inodes = set()
    order = 0
    count = 0

    for tid in files:
        path = os.path.join(folder, "s.%d" % tid)
        try:
            stream = open(path, encoding="utf-8", errors="replace")
        except OSError:
            return [], False, "no se leyeron los registros"
        with stream:
            for line in stream:
                count += 1
                if count % 4096 == 0 and time.monotonic() > until:
                    return [], False, "no se terminó de revisar lo registrado"
                line = line.rstrip("\n")
                stamp, _, rest = line.partition(" ")
                try:
                    when = float(stamp)
                except ValueError:
                    continue
                rest = rest.strip()
                if rest.startswith("---"):
                    continue
                if rest.startswith("+++ "):
                    if rest.startswith("+++ exited") or rest.startswith("+++ killed"):
                        code = None
                        found = re.match(r"\+\+\+ exited with (\d+)", rest)
                        if found:
                            code = int(found.group(1))
                        finished.append((when, tid, code))
                    continue
                found = SYS.match(rest)
                if not found:
                    continue
                name, args, result = found.groups()
                order += 1
                if name in ("clone", "clone3", "fork", "vfork"):
                    child = re.match(r"(\d+)", result)
                    if not child:
                        continue
                    child_pid = int(child.group(1))
                    if child_pid <= 0:
                        continue
                    is_thread = "CLONE_THREAD" in args
                    clones[child_pid] = (tid, is_thread, when)
                    if is_thread:
                        threads[child_pid] = tid
                    continue
                if name in ("execve", "execveat"):
                    if result.strip() != "0":
                        continue
                    quoted = QUOTED.search(args)
                    program = _unescape(quoted.group(1)).rsplit("/", 1)[-1] if quoted else ""
                    found_module = module_re.search(args)
                    module = found_module.group(1) if found_module else ""
                    execs.append((when, tid, program, module))
                    continue
                if name in ("exit", "exit_group"):
                    code = re.match(r"(-?\d+)", args)
                    value = int(code.group(1)) if code else None
                    exits.append((when, tid, value, name == "exit_group"))
                    continue
                if name in ("open", "openat", "openat2"):
                    if result.startswith("-"):
                        continue
                    resolved = _resolved(result)
                    if not resolved:
                        continue
                    relative = to_home(resolved)
                    if not (matches(relative, trap_roots, trap_files) or matches(relative, auto_roots, auto_files)):
                        continue
                    quoted = QUOTED.search(args)
                    end = quoted.end() if quoted else 0
                    flags = _flags_after(args, end)
                    if "O_DIRECTORY" in flags:
                        mode = "list"
                    elif any(one in flags for one in ("O_WRONLY", "O_RDWR", "O_CREAT", "O_TRUNC", "O_APPEND", "O_TMPFILE")):
                        mode = "write"
                    else:
                        mode = "read"
                    accesses.append((when, tid, relative, mode, order))
                    continue
                if name == "connect":
                    ip, target = _sockaddr(args)
                    if not ip:
                        continue
                    if result.startswith("-") and "EINPROGRESS" not in result:
                        continue
                    prefix_match = INODE.match(args)
                    inode = ""
                    if prefix_match:
                        digits = re.search(r"(\d+)", prefix_match.group(1))
                        inode = digits.group(1) if digits else ""
                    if ip == gateway and target == port:
                        if inode:
                            proxy_inodes.add(inode)
                        continue
                    connects.append((when, tid, ip, order))
                    continue
                if name in ("write", "writev", "sendto", "sendmsg"):
                    prefix_match = INODE.match(args)
                    if not prefix_match:
                        continue
                    digits = re.search(r"(\d+)", prefix_match.group(1))
                    if not digits or digits.group(1) not in proxy_inodes:
                        continue
                    quoted = QUOTED.search(args)
                    if not quoted:
                        continue
                    found_connect = CONNECT.search(quoted.group(1))
                    if found_connect:
                        connects.append((when, tid, found_connect.group(1), order))

    def tgid_of(tid):
        seen = set()
        while tid in threads and tid not in seen:
            seen.add(tid)
            tid = threads[tid]
        return tid

    resolved_execs = [(when, tgid_of(tid), program, module) for when, tid, program, module in execs]
    resolved_exits = {}
    for when, tid, code, group in exits:
        tgid = tgid_of(tid)
        if not group and tid != tgid:
            continue
        resolved_exits[tgid] = (when, code)
    for when, tid, code in finished:
        tgid = tgid_of(tid)
        if tgid not in resolved_exits:
            resolved_exits[tgid] = (when, code)

    # Paquetes: el nombre y la versión que quedaron instalados en node_modules.
    versions = {}

    def version_of(module):
        if not module:
            return ""
        if module in versions:
            return versions[module]
        value = module
        try:
            with open(os.path.join(module_path, module, "package.json"), "rb") as stream:
                manifest = json.loads(stream.read(200_000).decode("utf-8", "replace"))
            version = manifest.get("version") if isinstance(manifest, dict) else None
            if isinstance(version, str) and version:
                value = module + " " + version
        except Exception:
            pass
        versions[module] = value
        return value

    # La genealogía: cada proceso por su creación, no por un pid reciclable.
    known = set(tgid for _, tgid, _, _ in resolved_execs)
    fork_children = {child for child, (_, is_thread, _) in clones.items() if not is_thread}
    for pid in fork_children:
        known.add(pid)
        first_exec.setdefault(pid, clones[pid][2])
    for pid in leftovers:
        known.add(pid)
    module_of = {}
    for when, pid, program, module in sorted(resolved_execs, key=lambda one: one[0]):
        first_exec.setdefault(pid, when)
        if module:
            module_of[pid] = module
    ordered = sorted(known, key=lambda one: (first_exec.get(one, float("inf")), one))
    proc_of = {pid: number for number, pid in enumerate(ordered, 1)}
    parent_of = {}
    for pid in ordered:
        parent_tid = clones.get(pid, (0, False, 0))[0]
        parent_pid = tgid_of(parent_tid) if parent_tid else 0
        parent_of[pid] = proc_of.get(parent_pid, 0)
        if not module_of.get(pid) and parent_pid in module_of:
            module_of[pid] = module_of[parent_pid]

    manager_seen = False
    manager_code = None
    rows = []
    exec_pids = set()
    for when, pid, program, module in resolved_execs:
        if pid not in proc_of:
            continue
        exec_pids.add(pid)
        rows.append((when, 0, proc_of[pid], {
            "kind": "spawn", "proc": proc_of[pid], "pid": pid, "parent": parent_of.get(pid, 0),
            "program": program, "package": version_of(module_of.get(pid, ""))}))
    for pid in sorted(fork_children - exec_pids):
        if pid not in proc_of:
            continue
        rows.append((first_exec.get(pid, 0.0), 0, proc_of[pid], {
            "kind": "spawn", "proc": proc_of[pid], "pid": pid, "parent": parent_of.get(pid, 0),
            "program": "", "package": version_of(module_of.get(pid, ""))}))
    for when, tid, name, order in connects:
        pid = tgid_of(tid)
        if pid not in proc_of:
            continue
        rows.append((when, 1, order, {
            "kind": "connect", "proc": proc_of[pid], "name": name,
            "package": version_of(module_of.get(pid, ""))}))
    for when, tid, path, mode, order in accesses:
        pid = tgid_of(tid)
        if pid not in proc_of:
            continue
        rows.append((when, 1, order, {
            "kind": "access", "proc": proc_of[pid], "path": path, "mode": mode}))
    for pid, (when, code) in resolved_exits.items():
        if pid not in proc_of:
            continue
        rows.append((when, 2, proc_of[pid], {"kind": "exit", "proc": proc_of[pid]}))
        if pid == manager_pid:
            manager_seen = True
            manager_code = code

    # Lo que quedó vivo al terminar el gestor: una creación sin fin (persistencia).
    next_proc = max(proc_of.values() or [0]) + 1
    for pid, comm in leftovers.items():
        if pid not in proc_of:
            proc_of[pid] = next_proc
            next_proc += 1
        if pid in exec_pids or pid in fork_children:
            continue
        rows.append((time.time(), 3, proc_of[pid], {
            "kind": "spawn", "proc": proc_of[pid], "pid": pid,
            "parent": proc_of.get(manager_pid, 0), "program": comm or "proceso", "package": ""}))

    rows.sort(key=lambda one: (one[0], one[1], one[2]))
    events = []
    for number, (_, _, _, one) in enumerate(rows, 1):
        one = dict(one)
        for field, empty in (("pid", 0), ("parent", 0), ("program", ""), ("path", ""), ("mode", ""),
                             ("name", ""), ("package", "")):
            one.setdefault(field, empty)
        one["seq"] = number
        events.append(one)
    failure = bool(manager_seen and manager_code != 0)
    if not manager_seen:
        return events, False, "no se supo cómo terminó el gestor"
    return events, failure, ""


def main():
    try:
        request = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        if not isinstance(request, dict):
            raise ValueError
        run(request)
    except Exception:
        say({"kind": "lost", "why": "falló el observador"})


if __name__ == "__main__":
    main()
