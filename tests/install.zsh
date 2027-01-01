# Ayudas para las pruebas de instalar, comprobar y desinstalar. Todo pasa dentro de $T, que hace de Mac.

source "$REPO/tests/build.zsh"

ID=dev.maccodeguard
REAL_PYTHON=/Library/Developer/CommandLineTools/usr/bin/python3
A_COMMIT=3fa9c1d0e2b4a6978877665544332211ffeeddcc

# stage: lo que deja build.zsh, en $STAGE. Es una copia para cambiarla. Se compila una vez por corrida, con un
# compilador simulado: las apps están firmadas de verdad, pero sus programas no hacen nada.
stage() {
  local made=$TMPDIR/made
  if [[ ! -e $made.ready ]]; then
    fast_clone "$made"
    build "$made"
    built_with "$made" 0
    touch "$made.ready"
  fi
  STAGE=$T/stage
  rm -rf "$STAGE"
  cp -Rp "$(built "$made")/stage" "$STAGE"
}

# use_mac CARPETA: las rutas de la Mac simulada que hay ahí. $SYSTEM hace de «/».
use_mac() {
  T=${1:A}
  SYSTEM=$T/root
  SUPPORT="$SYSTEM/Library/Application Support"
  INSTALLED=$SUPPORT/MacCodeGuard
  LAUNCH=$SYSTEM/Library/LaunchAgents
  HOSTS=$SYSTEM/etc/hosts
}

# mac: una Mac sin mac-code-guard.
mac() {
  make_home
  use_mac "$T"
  local tools=$SYSTEM/Library/Developer/CommandLineTools
  local version=$tools/Library/Frameworks/Python3.framework/Versions/3.9/bin
  mkdir -p "$SUPPORT/Otra App" "$LAUNCH" "$tools/usr/bin" "$version"
  ln -s ../../Library/Frameworks/Python3.framework/Versions/3.9/bin/python3.9 "$tools/usr/bin/python3"
  print -rl -- '#!/bin/sh' "exec $REAL_PYTHON \"\$@\"" > "$version/python3.9"
  chmod 755 "$version/python3.9"
  print -rl -- '127.0.0.1 localhost' '10.0.0.7 impresora # la mía' > "$HOSTS"
  print x > "$LAUNCH/zz.otra.plist"
  APPLE_PYTHON=$version/python3.9
}

# old_python: el de Apple contesta bien, pero es viejo.
old_python() {
  print -rl -- '#!/bin/sh' 'case $* in *sys.version_info*) exit 1 ;; esac' "exec $REAL_PYTHON \"\$@\"" > "$APPLE_PYTHON"
  chmod 755 "$APPLE_PYTHON"
}

# as_root PROGRAMA ARGUMENTO…: el paso de administrador. Deja lo que imprime en OUT y su código en CODE.
as_root() {
  CODE=0
  OUT=$(cd / && env -i HOME="$T/home" MACGUARD_TEST_ROOT="$T" /bin/zsh -f "$@" 2>&1) || CODE=$?
}
install_root() { as_root "${SCRIPT:-$STAGE/install/install-root.zsh}" "${@:-$STAGE}"; }
uninstall_root() { as_root "${SCRIPT:-$INSTALLED/install/uninstall-root.zsh}" "$@"; }

# pressing TECLAS VECES PROGRAMA ARGUMENTO…: igual, en una Terminal donde alguien aprieta esas teclas desde que el programa crea
# ~/now. Mira keys.py. Con 124 se congeló.
pressing() {
  rm -f "$T/home/now"
  CODE=0
  OUT=$(cd / && env -i HOME="$T/home" MACGUARD_TEST_ROOT="$T" "$PYTHON" -I -B "$REPO/tests/keys.py" "$1" "$2" \
    /bin/zsh -f "${@:3}" 2>&1) || CODE=$?
}
# notes_the_trap ARCHIVO…: crean ~/now al llegar a la línea desde la que ninguna tecla los interrumpe.
notes_the_trap() { sed -i '' "/^ *trap '' /s/ TSTP/&; : > ~\/now/" "$@"; }

# installed: una Mac con lo que hay en $STAGE ya instalado, y un dominio y un archivo propios.
installed() {
  mac
  stage
  install_root
  exits 0
  print -rl -- 'domain mi-sitio.com' 'file .config/alias.zsh' > "$INSTALLED/etc/own-list"
  install_root
  exits 0
  says LAUNCHER=kept
}

# broken_script NOMBRE BUSCAR PONER: una copia de install-root.zsh con ese cambio, en $T/NOMBRE.
broken_script() {
  "$PYTHON" -I -B -c '
import sys
source, target, old, new = sys.argv[1:]
text = open(source, encoding="utf-8").read()
if text.count(old) != 1: sys.exit(f"{old} está {text.count(old)} veces")
open(target, "w", encoding="utf-8").write(text.replace(old, new))' "$STAGE/install/install-root.zsh" "$T/$1" "$2" "$3"
}

# new_app: en $STAGE, otra versión de la lanzadora, firmada.
new_app() {
  local app=$STAGE/MacCodeGuard.app
  print '# otra' >> "$app/Contents/MacOS/MacCodeGuard"
  codesign -f -s - -o runtime -i $ID.launcher "$app" 2>/dev/null
  print -r -- ${(l:64::b:)} > "$STAGE/MacCodeGuard.srchash"
}

# inode RUTA
inode() { /usr/bin/stat -f %i "$1"; }

# snapshot CARPETA: todo lo que tiene, con sus permisos, dueños, listas de acceso, contenido e inodos.
snapshot() {
  (cd "$1" && /usr/bin/find . -exec /usr/bin/stat -f '%N %HT %Sp %u %i %Y' '{}' + | sort &&
    /usr/bin/find . -acl -print && /usr/bin/find . -type f -exec /usr/bin/shasum '{}' + | sort)
}
# contents CARPETA: sin inodos, dueños ni la ruta de Python, para comparar lo instalado en dos Macs.
contents() {
  (cd "$1" && /usr/bin/find . -exec /usr/bin/stat -f '%N %HT %Sp %Y' '{}' + | sort &&
    /usr/bin/find . -type f ! -path ./etc/python -exec /usr/bin/shasum '{}' + | sort)
}

# unchanged ANTES: la Mac está igual que cuando se tomó ANTES con `snapshot`.
unchanged() {
  local now=$(snapshot "$SYSTEM")
  [[ $now == "$1" ]] && return
  print -r -- 'Algo cambió:'
  diff <(print -r -- "$1") <(print -r -- "$now")
  return 1
}

# only_ours_is_there: no quedó nada a medias.
only_ours_is_there() {
  same "$(cd "$SUPPORT" && print -r -- *(DN))" 'MacCodeGuard Otra App'
  same "$(cd "$LAUNCH" && print -r -- *(DN))" "$ID.bar.plist $ID.launcher.plist $ID.update.plist zz.otra.plist"
}

# refuses TEXTO…: no instala, no cambia nada y lo dice.
refuses() {
  local before=$(snapshot "$SYSTEM")
  install_root
  if (( CODE != 1 )); then print -r -- "Con $*:"; exits 1; fi
  says 'No se instaló nada: ' "$@"
  unchanged "$before"
}

# --- La sesión de la persona ---

# session: launchd, `open` y `defaults` simulados. Anotan lo que les piden en $T/asked. `open` sigue simulado para que
# ninguna prueba abra ventanas de verdad, aunque los programas ya no lo usen.
#   $T/loaded/NOMBRE    ese agente está cargado. Tiene su pid
#   $T/off              los agentes que la persona apagó en Ajustes
#   $T/fails            cuántas veces más falla bootstrap
#   $T/stays            cuántas veces más dice que un agente sigue, después de bootout
#   $T/started.NOMBRE   la hora en que empezó su programa, en segundos. Sin este archivo, la hora en que cargó
#   $T/slow             cuántos segundos tarda ps en terminar después de contestar, como en una Mac ocupada
# Al cargar la vigilancia corre $T/watch, que hace de vigilancia: por defecto dice que tiene el permiso.
session() {
  mkdir -p "$T/loaded" "$T/tmp"
  : > "$T/asked"
  print 0 > "$T/fails"
  print 0 > "$T/stays"
  touch "$T/off"
  ROOT_DIR=$INSTALLED DATA="$T/home/Library/Application Support/MacCodeGuard"
  script launchctl "T='$T' LAUNCH='$LAUNCH' INSTALLED='$INSTALLED'"'
    echo "launchctl $*" >> "$T/asked"
    name=${2##*.}
    case $1 in
      print)
        [ -e "$T/loaded/$name" ] || { echo "Could not find service" >&2; exit 113; }
        case $name in
          launcher) program=$INSTALLED/MacCodeGuard.app/Contents/MacOS/MacCodeGuard ;;
          bar) program=$INSTALLED/MacCodeGuardBar.app/Contents/MacOS/MacCodeGuardBar ;;
          *) program=/bin/zsh ;;
        esac
        printf "%s = {\n\tactive count = 1\n\tpath = %s\n\ttype = LaunchAgent\n" "$2" "$LAUNCH/dev.maccodeguard.$name.plist"
        printf "\tstate = %s\n\n\tprogram = %s\n" "$(cat "$T/state.$name" 2>/dev/null || echo running)" "$program"
        printf "\targuments = {\n\t\t%s\n\t}\n\n\tenvironment = {\n\t\tstate => x\n\t\tpid = 7\n\t\tX => a\n\tstate = nada\n\t}\n\n" "$program"
        printf "\truns = 1\n\tpid = %s\n\tlast exit code = %s\n}\n" "$(cat "$T/loaded/$name")" \
          "$(cat "$T/exit.$name" 2>/dev/null || echo "(never exited)")"
        if [ -e "$T/leaving.$name" ]; then
          left=$(cat "$T/leaving.$name")
          [ "$left" -gt 1 ] && echo $((left - 1)) > "$T/leaving.$name" || rm "$T/leaving.$name" "$T/loaded/$name"
        fi ;;
      print-disabled)
        echo "disabled services = {"
        while read -r name; do printf "\t\"dev.maccodeguard.%s\" => disabled\n" "$name"; done < "$T/off"
        echo "}" ;;
      bootout)
        [ -e "$T/loaded/$name" ] || exit 3
        stays=$(cat "$T/stays")
        if [ "$stays" -gt 0 ]; then echo "$stays" > "$T/leaving.$name"; else rm "$T/loaded/$name"; fi ;;
      bootstrap)
        name=${3%.plist} name=${name##*.}
        fails=$(cat "$T/fails")
        if [ "$fails" -gt 0 ]; then echo $((fails - 1)) > "$T/fails"; exit 5; fi
        ! grep -qx "$name" "$T/off" || exit 5
        [ -e "$3" ] && [ ! -e "$T/loaded/$name" ] || exit 5
        case $name in launcher) echo 101 ;; bar) echo 102 ;; *) echo 103 ;; esac > "$T/loaded/$name"
        [ $name != launcher ] || . "$T/watch" ;;
    esac'
  : > "$T/processes"
  script ps "T='$T'"'
    started() {
      date -r "$(cat "$T/started.$1" 2>/dev/null || stat -f %m "$T/loaded/$1")" "+%a %b %e %T %Y"
    }
    trap "sleep $(cat "$T/slow" 2>/dev/null || echo 0)" EXIT
    case $* in
      "-axo uid=,comm=") cat "$T/processes" ;;
      "-o lstart=,comm= -p 101") echo "$(started launcher)     '"$INSTALLED"'/MacCodeGuard.app/Contents/MacOS/MacCodeGuard" ;;
      "-o lstart=,comm= -p 102") echo "$(started bar)     '"$INSTALLED"'/MacCodeGuardBar.app/Contents/MacOS/MacCodeGuardBar" ;;
      *) exit 1 ;;
    esac'
  script open "echo \"open \$*\" >> '$T/asked'"
  script defaults "echo \"defaults \$*\" >> '$T/asked'"
  stub id 'staff everyone'  # que no dependa de quién corre las pruebas
  watch_says 1
  print -rl -- 'pause() { zselect -t 5; }' 'ANSWER_LIMIT=1.5 STOP_LIMIT=1' > "$T/overrides.zsh"
}

# watch_says PERMISO [HALLAZGO…]: la vigilancia guardará eso cuando la carguen. PERMISO es 1, 0 o unknown.
watch_says() {
  : > "$T/findings"
  (( $# < 2 )) || printf '%s\0' "${@[2,-1]}" > "$T/findings"
  print -r -- "$PYTHON -I -B '$REPO/src/lib/events.py' '$DATA' reconcile --sections 1,2,3,4,5,6,7,8,9,10,11,12,13 \
    --full --fda $1 ${BLOCKED_SECTIONS:+--blocked $BLOCKED_SECTIONS} < '$T/findings'" > "$T/watch"
}
watch_now() { sh "$T/watch" 2>/dev/null || true; }  # sale con error si encuentra algo dañado

# red_without_a_name: el ícono está rojo y la lista de lo que sigue abierto se perdió. Así queda cuando otro programa la borra.
red_without_a_name() {
  watch_now
  "$PYTHON" -I -B -c '
import json, sys
with open(sys.argv[1]) as file: status = json.load(file)
status.update(state="alert", message="Falta confirmar si una alerta sigue abierta", unreviewed=0)
with open(sys.argv[1], "w") as file: json.dump(status, file)' "$DATA/status.json"
  print '{}' > "$DATA/open.json"
}

# status_is_from SEGUNDOS: lo último que dijo la vigilancia es de hace tanto. Con un número negativo, del futuro.
status_is_from() {
  "$PYTHON" -I -B -c '
import datetime, json, sys
with open(sys.argv[1]) as file: status = json.load(file)
when = datetime.datetime.now().astimezone() - datetime.timedelta(seconds=int(sys.argv[2]))
status["ts"] = when.isoformat(timespec="seconds")
with open(sys.argv[1], "w") as file: json.dump(status, file)' "$DATA/status.json" $1
}

# person PROGRAMA ARGUMENTO…: lo corre como la persona, sin Terminal. Deja lo que imprime en OUT y su código en CODE.
# Con WITH=(NOMBRE=VALOR…), su Terminal tiene además esas variables.
WITH=()
person() {
  CODE=0
  OUT=$(cd "$T/home" && become_person "$@" 2>&1 < /dev/null) || CODE=$?
}
become_person() {
  exec env -i HOME="$T/home" USER=persona PATH="$T/bin:/usr/bin:/bin" SHELL=/bin/zsh TMPDIR="$T/tmp" \
    MACGUARD_TEST_ROOT="$T" PYTHON="$PYTHON" "${WITH[@]}" /bin/zsh -f "$@"
}
# answering RESPUESTAS PROGRAMA ARGUMENTO…: igual, en una Terminal donde alguien contesta una línea a cada pregunta.
answering() {
  CODE=0
  OUT=$(become_person_at_terminal "$@" 2>&1) || CODE=$?
}
become_person_at_terminal() {
  cd "$T/home"
  exec env -i HOME="$T/home" USER=persona PATH="$T/bin:/usr/bin:/bin" SHELL=/bin/zsh TMPDIR="$T/tmp" \
    MACGUARD_TEST_ROOT="$T" PYTHON="$PYTHON" "$PYTHON" -I -B -c '
import os, pty, signal, sys
signal.alarm(60)
answers, *command = sys.argv[1:]
pid, terminal = pty.fork()
if not pid:
    os.execv("/bin/zsh", ["/bin/zsh", "-f", *command])
waiting = answers.splitlines(keepends=True)
said = b""
while True:
    try:
        piece = os.read(terminal, 4096)
    except OSError:
        break
    if not piece:
        break
    os.write(1, piece.replace(b"\r\n", b"\n"))
    said = (said + piece)[-9:]
    if waiting and said.endswith((b"] ", b": ")):  # espera cada pregunta: antes, Ctrl+C no le llegaría a nadie
        os.write(terminal, waiting.pop(0).encode())
        said = b""
code = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
sys.exit(code if code >= 0 else 128 - code)' "$@"
}

# asked: lo que se pidió a launchd, sin las preguntas.
asked() { grep -v '^launchctl print' "$T/asked" | sed "s|$LAUNCH|LAUNCH|; s|gui/$UID|GUI|; s|$ID|ID|g; s|$INSTALLED|ROOT|"; }

# lacks TEXTO…: lo último que se imprimió no lo tiene.
lacks() {
  local text
  for text in "$@"; do
    [[ $OUT != *"$text"* ]] || { print -r -- "Sobra «$text» en: $OUT"; return 1; }
  done
}

# working: mac-code-guard instalado y andando, con el clon en $CLONE, que es el repositorio.
working() {
  installed
  session
  CLONE=$REPO
  cp "$INSTALLED/install/build.zsh" "$T/build.zsh"
  cp "$REPO/install/build.zsh" "$INSTALLED/install/build.zsh"  # el de la prueba usa un compilador simulado
  mkdir -p "$DATA"
  person "$CLONE/install/setup-user.zsh"
  person "$CLONE/install/start.zsh"
  exits 0
  : > "$DATA/baseline.txt"  # ya terminó la instalación
  : > "$T/asked"
}

verify() { person "$CLONE/install/verify.zsh"; }

# each_is_wrong DAÑO ARREGLO TEXTO …: con cada daño, verify.zsh dice ese texto y todo lo demás sigue bien. Al final, y ya
# arreglado, todo está bien.
each_is_wrong() {
  local damage repair said
  local -a wrong
  for damage repair said in "$@"; do
    eval "$damage"
    verify
    if (( CODE != 1 )); then print -r -- "Con: $damage"; exits 1; fi
    says "$said" 'Algo no está bien'
    wrong=(${(M)${(f)OUT}:#Mal: *})
    [[ $damage == *(LAUNCH/com|LAUNCH/dev|'mv "$LAUNCH')* ]] || same "$#wrong $wrong" "1 $wrong[1]"  # lo demás sigue bien
    eval "$repair"
  done
  verify
  exits 0
}
