# Pruebas de install/update.command, lo que abre «Instalar…» en la Terminal. Lo que descarga, compila y termina es
# update_install.py, que tiene sus propias pruebas: aquí solo anota que corrió. launchd y sudo son simulados.

source "$REPO/tests/install.zsh"

# ready [VERSIÓN]: tiene la 1.0.0 andando y sin alertas, la búsqueda encontró VERSIÓN, y la persona es administradora.
# prepare_says y finish_says dicen cómo sale cada parte.
ready() {
  mac
  session
  stub id 'staff admin everyone'
  mkdir -p "$INSTALLED/install" "$DATA"
  cp -R "$REPO/src/"* "$INSTALLED"
  cp "$REPO/install/"{shared.zsh,state.py,update.command} "$INSTALLED/install"
  print 1.0.0 > "$INSTALLED/VERSION"
  : > "$DATA/baseline.txt"
  : > "$T/ran"
  watch_now
  STAGE=$T/home/Library/Caches/mac-code-guard-build/stage
  CLONE="$T/home/un clon"
  mkdir -p "$CLONE" "${STAGE:h}"
  print -r -- "{\"clone\": \"$CLONE\"}" > "$DATA/config.json"
  found ${1-2.0.0}
  prepare_says 0 "{\"ok\": true, \"message\": \"\", \"stage\": \"$STAGE\"}"
  finish_says 0 '{"ok": true, "message": "mac-code-guard se actualizó a la versión 2.0.0."}'
  print -r -- "#!$PYTHON
import pathlib, sys, time
folder = pathlib.Path('$T')
with open(folder / 'ran', 'a') as file: print('update_install', *sys.argv[1:], file=file)
said = folder / sys.argv[1]
step, _, seconds = (folder / 'slow').read_text().partition(' ') if (folder / 'slow').exists() else ('', '', '')
if step == sys.argv[1]:
    with open('/dev/tty', 'w') as terminal: terminal.write('espera: ')
    time.sleep(float(seconds))
code, text = said.read_text().split('\n', 1)
print(text, end='')
(folder / 'ended').write_text(sys.argv[1])
sys.exit(int(code))" > "$INSTALLED/repos/update_install.py"
  check_says 0 'Todo limpio.'
  admin_installs 2.0.0
}
found() { print -r -- "{\"version\": \"$1\", \"summary\": \"x\", \"error\": null, \"checked\": null}" > "$DATA/update.json"; }
prepare_says() { print -r -- "$1"$'\n'"$2" > "$T/prepare"; }
finish_says() { print -r -- "$1"$'\n'"$2" > "$T/finish"; }
# check_says CÓDIGO TEXTO: lo que encuentra la revisión que se pide cuando la vigilancia no está mirando.
check_says() {
  print -r -- "print -r -- \"revisión \$*\" >> '$T/ran'; print -r -- ${(qq)2}; exit $1" > "$INSTALLED/mac-code-guard.zsh"
}
# admin_installs VERSIÓN [CÓDIGO]
admin_installs() {
  script sudo "echo \"sudo \$*\" >> '$T/ran'
echo $1 > '$INSTALLED/VERSION'
echo 'Quedó instalada la versión $1 en «x».'
echo LAUNCHER=kept
exit ${2:-0}"
}

# opened RESPUESTAS: la app abre el archivo con la Terminal, y la persona contesta ahí. La última es el Intro del final.
opened() { answering "$1" -c '"$0"' "$INSTALLED/install/update.command"; }
ran() { same "$(sed "s|$STAGE|STAGE|g" "$T/ran")" "${(F)@}"; }

SUDO='sudo -k /bin/zsh -f STAGE/install/install-root.zsh STAGE'
WAITS='Aprieta Intro para terminar:'

test_steps_of_an_update() {
  ready
  same "$(/usr/bin/stat -f %Lp "$REPO/install/update.command")" 755
  same "$(head -1 "$REPO/install/update.command")" '#!/bin/zsh -f'
  opened $'\n'
  exits 0
  ran 'update_install prepare 2.0.0' $SUDO 'update_install finish 2.0.0'
  says 'de la versión 1.0.0 a la 2.0.0' "sudo -k /bin/zsh -f '$STAGE/install/install-root.zsh' '$STAGE'" 'o tu huella' \
    'mac-code-guard se actualizó a la versión 2.0.0.' $WAITS
  lacks LAUNCHER= '"ok"'
}

# Nada de esto llega a pedir la contraseña.
test_nothing_starts_if_it_should_not() {
  local version
  for version in 1.0.0 0.9.9 '' 'x; reboot'; do
    ready "$version"
    opened $'\n'
    exits 1
    ran ''
    says 'No hay una versión nueva' $WAITS
  done
  ready
  stub id 'staff everyone'
  opened $'\n'
  exits 1
  ran ''
  says 'no es administrador' '«Instalar…»' $WAITS
  ready
  person "$INSTALLED/install/update.command"  # sin Terminal
  exits 2
  ran ''
  says 'No cambió nada'
  lacks $WAITS
}

test_an_alert_stops_it() {
  ready
  watch_says 1 alerta 2 known_process x 'Hay un programa conocido' detalle 'qué hacer'
  watch_now
  opened $'\n'
  exits 3
  ran ''
  says 'Hay una alerta sin resolver' '  - Hay un programa conocido' 'No se instaló nada' $WAITS
  print -r -- '{' > "$DATA/open.json"
  opened $'\n'
  exits 3
  ran ''
  says 'No se pudo leer si hay una alerta' $WAITS
  ready
  red_without_a_name
  opened $'\n'
  exits 3
  ran ''
  says 'No se pudo leer si hay una alerta' $WAITS
  # Aparece mientras se compila: se mira otra vez antes de pedir la contraseña.
  ready
  print -r -- "import subprocess; subprocess.run(['/bin/sh', '$T/watch'])" >> "$T/appears"
  sed -i '' "s|^said = .*|&; exec(open('$T/appears').read())|" "$INSTALLED/repos/update_install.py"
  watch_says 1 alerta 2 known_process x 'Hay un programa conocido' detalle 'qué hacer'
  opened $'\n'
  exits 3
  ran 'update_install prepare 2.0.0'
  says 'Hay una alerta sin resolver' 'No se instaló nada' $WAITS
}

# Con la vigilancia detenida nadie está mirando la Mac.
test_the_watch_is_stopped() {
  ready
  status_is_from 259200
  opened $'\n'
  exits 0
  ran 'revisión --check' 'update_install prepare 2.0.0' $SUDO 'update_install finish 2.0.0'
  local code said
  for code said in 1 'ALERTA · 2. Procesos' 5 'A mac-code-guard le falta una parte'; do
    ready
    status_is_from 259200
    check_says $code "$said"
    opened $'\n'
    exits $(( code == 1 ? 3 : 1 ))
    ran 'revisión --check'
    says "$said" 'No se instaló nada' $WAITS
  done
}

test_says_why_it_failed() {
  ready
  prepare_says 1 '{"ok": false, "message": "El clon tiene cambios locales.\u001b[2J"}'
  opened $'\n'
  exits 1
  ran 'update_install prepare 2.0.0'
  says 'El clon tiene cambios locales.' 'No se instaló nada' 'sigue la 1.0.0' $WAITS
  lacks $'\e'
  local said
  for said in '' 'no es json' '[]' '{"ok": "sí"}' '{"ok": true}'; do  # solo vale una respuesta que se entiende
    ready
    prepare_says 0 "$said"
    opened $'\n'
    exits 1
    ran 'update_install prepare 2.0.0'
    says 'No se instaló nada' $WAITS
  done
  ready
  script sudo "echo sudo >> '$T/ran'; echo 'sudo: 3 incorrect password attempts' >&2; exit 1"
  opened $'\n'
  exits 1
  ran 'update_install prepare 2.0.0' sudo
  says '3 incorrect password attempts' 'No se instaló nada' 'sigue la 1.0.0' $WAITS
}

# La versión nueva ya está puesta: la ventana de la app ya no ofrece instalarla, y hay que decir cómo terminar.
test_half_done_says_how_to_finish() {
  ready
  admin_installs 2.0.0 3
  opened $'\n'
  exits 1
  ran 'update_install prepare 2.0.0' $SUDO
  says 'Quedó a medias' "zsh '$CLONE/install.zsh'" $WAITS
  lacks 'No se instaló nada'
  ready
  finish_says 1 '{"ok": false, "message": "No se terminó la actualización:\nFalta confirmar avisos"}'
  opened $'\n'
  exits 1
  says 'Falta confirmar avisos' 'Quedó a medias' "zsh '$CLONE/install.zsh'" $WAITS
}

test_ctrl_c() {
  ready
  print prepare 30 > "$T/slow"
  opened $'\x03\n\n'
  exits 130
  ran 'update_install prepare 2.0.0'
  says 'No se instaló nada' 'sigue la 1.0.0' $WAITS
  lacks Traceback 'Quedó a medias'
  ready
  script sudo "printf 'espera: ' > /dev/tty; sleep 30"
  opened $'\x03\n\n'
  exits 130
  ran 'update_install prepare 2.0.0'
  says 'No se instaló nada' $WAITS
  # install-root.zsh ya empezó a cambiar algo: no le hace caso, y termina.
  ready
  sed -i '' "2s|^|trap '' INT; printf 'espera: ' > /dev/tty; sleep 1; |" "$T/bin/sudo"
  opened $'\x03\n\n'
  exits 130
  says 'Quedó a medias' "zsh '$CLONE/install.zsh'" $WAITS
  lacks 'No se instaló nada'
  ready
  print finish 30 > "$T/slow"
  opened $'\x03\n\n'
  exits 130
  says 'Quedó a medias' "zsh '$CLONE/install.zsh'" $WAITS
  lacks Traceback 'No se instaló nada'
}

# Con la versión nueva ya puesta, cerrar la ventana no la deja a medias: termina sola.
test_closing_the_window_does_not_cut_it() {
  ready
  print finish 1 > "$T/slow"
  (cd "$T/home" && env -i HOME="$T/home" PATH="$T/bin:/usr/bin:/bin" SHELL=/bin/zsh TMPDIR="$T/tmp" MACGUARD_TEST_ROOT="$T" \
    PYTHON="$PYTHON" "$PYTHON" -I -B -c '
import os, pty, signal, sys
signal.alarm(60)
pid, terminal = pty.fork()
if not pid:
    os.execv(sys.argv[1], sys.argv[1:])
said = b""
while not said.endswith(b"espera: "):
    said += os.read(terminal, 4096)
os.close(terminal)
os.waitpid(pid, 0)' "$INSTALLED/install/update.command")
  ran 'update_install prepare 2.0.0' $SUDO 'update_install finish 2.0.0'
  same "$(<"$T/ended")" finish
}

# Un Intro de más mientras esperaba no cierra la ventana antes de que se lea.
test_an_early_enter_does_not_close_it() {
  ready
  print prepare 1 > "$T/slow"
  (cd "$T/home" && env -i HOME="$T/home" PATH="$T/bin:/usr/bin:/bin" SHELL=/bin/zsh TMPDIR="$T/tmp" MACGUARD_TEST_ROOT="$T" \
    PYTHON="$PYTHON" "$PYTHON" -I -B -c '
import os, pty, signal, sys, time
signal.alarm(60)
pid, terminal = pty.fork()
if not pid:
    os.execv(sys.argv[1], sys.argv[1:])
def wait_for(text):
    said = b""
    while not said.endswith(text):
        said += os.read(terminal, 4096)
wait_for(b"espera: ")
os.write(terminal, b"\n")
wait_for(b"terminar: ")
time.sleep(0.5)
if os.waitpid(pid, os.WNOHANG)[0]: sys.exit("se cerró sin que nadie la leyera")
os.write(terminal, b"\n")
try:
    while os.read(terminal, 4096): pass  # sin leer lo que queda, no termina de cerrarse
except OSError:
    pass
os.waitpid(pid, 0)' "$INSTALLED/install/update.command")
}

# Una actualización que se cortó: ya no hay nada más nuevo, y falta terminar.
test_says_how_to_finish_one_that_was_cut() {
  ready 1.0.0
  opened $'\n'
  exits 1
  says 'No hay una versión nueva' 'se cortó' "zsh '$CLONE/install.zsh'"
}

# El paso de administrador reemplaza la carpeta donde está este archivo mientras corre. Termina la versión nueva.
test_its_folder_is_replaced_while_it_runs() {
  installed
  session
  stub id 'staff admin everyone'
  local made=$STAGE
  local version=$(<"$INSTALLED/VERSION") before
  mkdir -p "$DATA"
  : > "$DATA/baseline.txt"
  watch_now
  print -r -- "{\"clone\": \"$T/home\"}" > "$DATA/config.json"
  found 9999.0.0
  STAGE=$T/home/Library/Caches/mac-code-guard-build/stage
  mkdir -p "${STAGE:h}"
  cp -Rp "$made" "$STAGE"
  print 9999.0.0 > "$STAGE/VERSION"
  local folder
  for folder in "$INSTALLED" "$STAGE/src"; do
    chmod -R u+w "$folder/repos"
    print -r -- "import sys
with open('$T/ran', 'a') as file: print('${${(M)folder:#$STAGE*}:+nueva }update_install', *sys.argv[1:], file=file)
print('{\"ok\": true, \"message\": \"listo\", \"stage\": \"$STAGE\"}')" > "$folder/repos/update_install.py"
  done
  script sudo "shift; cd /; exec env -i HOME='$T/home' MACGUARD_TEST_ROOT='$T' \"\$@\""
  before=$(inode "$INSTALLED/install/update.command")
  opened $'\n'
  exits 0
  ran 'update_install prepare 9999.0.0' 'nueva update_install finish 9999.0.0'
  says "de la versión $version a la 9999.0.0" listo $WAITS
  same "$(<"$INSTALLED/VERSION")" 9999.0.0
  [[ $(inode "$INSTALLED/install/update.command") != $before ]]
  same "$(/usr/bin/stat -f %Lp "$INSTALLED/install/update.command")" 755
}
