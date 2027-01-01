# Pruebas de install.zsh: el orden de los pasos y cuándo se detiene. Casi todas usan pasos falsos, que solo anotan que
# corrieron; la última, los de verdad. launchd, sudo y el compilador son siempre simulados.

source "$REPO/tests/install.zsh"

OFFICIAL=https://github.com/diegofcornejo/mac-code-guard

# step NOMBRE CÓDIGO TEXTO [ORDEN]: lo que hará ese paso: ORDEN, decir TEXTO y salir con CÓDIGO.
step() {
  print -r -- "${4-}
print -r -- ${(qq)3}
exit $2" > "$T/steps/$1"
}

# ready: una Mac de una persona que es administradora, sin mac-code-guard y con un clon en ~/clon. Los pasos dicen lo de
# siempre. En $T/ran queda cuáles corrieron, con sus argumentos.
ready() {
  mac
  session
  stub id 'staff admin everyone'
  rm -rf "$DATA" "$INSTALLED"
  mkdir -p "$T/steps"
  : > "$T/ran"
  CLONE=$T/home/clon
  STAGE=$T/home/Library/Caches/mac-code-guard-build/stage
  mkdir -p "$CLONE/"{install,src} "${STAGE:h}"
  cp "$REPO/install.zsh" "$CLONE"
  cp "$REPO/install/"{shared.zsh,state.py} "$CLONE/install"
  cp -R "$REPO/src/lib" "$CLONE/src"
  print 2.0.0 > "$CLONE/VERSION"
  local name
  for name in check-prereqs build setup-user start verify; do fake "$CLONE/install/$name.zsh" $name; done
  fake "$CLONE/src/mac-code-guard.zsh" revisión
  fake "$T/guard" instalado
  step check-prereqs 0 $'Bien: macOS 15.2.\nNota: viene de '$OFFICIAL$'.git\nTodo listo para instalar.'
  step revisión 5 'Resultado: 2 avisos, pero la revisión quedó incompleta.'
  step build 0 "Listo: el resultado está en $STAGE"
  step setup-user 0 $'~/.npmrc: ya tenía todo.\n\nCómo quedó:\n  npm: listo.\n  Terminal: listo. Abre una Terminal nueva para que empiece.'
  step start 0 $'Bien: la vigilancia cargó.\nBien: la vigilancia contesta y tiene el permiso de Acceso total al disco.'
  step verify 0 'Todo está instalado y funcionando.'
  step instalado 0 'Listo: se guardó la línea base y la vigilancia está activa. No tienes que hacer nada más.'
  admin_installs 2.0.0
}
# fake RUTA NOMBRE: un paso falso.
fake() {
  print -r -- "#!/bin/zsh -f
print -r -- \"$2 \$*\" >> '$T/ran'
source '$T/steps/$2'" > "$1"
}
# admin_installs VERSIÓN [CÓDIGO]: sudo anota lo que recibe y, en lugar de install-root.zsh, deja instalada esa versión.
admin_installs() {
  script sudo "echo \"sudo \$*\" >> '$T/ran'
mkdir -p '$INSTALLED' && echo $1 > '$INSTALLED/VERSION' && cp '$T/guard' '$INSTALLED/mac-code-guard.zsh'
echo 'Quedó instalada la versión $1 en «x».'
echo 'La app lanzadora es nueva: si quieres vigilar tu navegador, hay que darle otra vez el permiso.'
echo LAUNCHER=replaced
exit ${2:-0}"
}
# finished: ya estaba instalado, y la instalación se terminó.
finished() {
  mkdir -p "$INSTALLED" "$DATA"
  print 1.0.0 > "$INSTALLED/VERSION"
  : > "$DATA/baseline.txt"
  watch_now
}

# installs RESPUESTAS: la persona corre install.zsh en su Terminal.
installs() { answering "${1-}" "$CLONE/install.zsh"; }
ran() { same "$(sed "s|$STAGE|STAGE|g; s|$CLONE|CLON|g; s| *\$||" "$T/ran")" "${(F)@}"; }
no_password() { not grep -q sudo "$T/ran"; }
asks_for_the_window() { [[ -f $DATA/request-show-window ]]; }

SUDO='sudo -k /bin/zsh -f STAGE/install/install-root.zsh STAGE'

test_steps_of_a_new_mac() {
  ready
  installs
  exits 0
  ran 'check-prereqs --clone CLON' 'revisión --check' build $SUDO 'setup-user --clone CLON' start 'verify --not-finished'
  says '✓ No hay alertas. Resultado: 2 avisos' 'Es normal' 'los avisos los verás al final, en la ventana' \
    "sudo -k /bin/zsh -f '$STAGE/install/install-root.zsh' '$STAGE'" '✓ Quedó instalada la versión 2.0.0' \
    'pulsa «Terminar la instalación»' 'Abre una Terminal nueva'
  # Lo de siempre no se repite, y lo que no es cierto tampoco: macOS pudo conservar el permiso.
  lacks LAUNCHER= 'otra vez el permiso' 'ya tenía todo' Mal: Ojo:
  asks_for_the_window
  [[ ! -e $DATA/baseline.txt ]]
}

# Con la línea base, la vigilancia ya está mirando: no hace falta revisar antes, y termina solo.
test_steps_of_an_update() {
  ready
  finished
  installs
  exits 0
  ran 'check-prereqs --clone CLON' build $SUDO 'setup-user --clone CLON' start 'instalado --finish-install' verify
  says '✓ Quedó instalada la versión 2.0.0' 'Listo: mac-code-guard está en la versión 2.0.0.'
  lacks 'Terminar la instalación'
  not asks_for_the_window
}

# Se cortó antes de terminar: nadie estaba mirando la Mac.
test_half_installed_is_checked_again() {
  ready
  finished
  rm "$DATA/baseline.txt"
  installs
  exits 0
  ran 'check-prereqs --clone CLON' 'revisión --check' build $SUDO 'setup-user --clone CLON' start 'verify --not-finished'
  asks_for_the_window
  # Lo que quedó de una instalación que ya se quitó no cuenta.
  ready
  mkdir -p "$DATA"
  : > "$DATA/baseline.txt"
  installs
  exits 0
  grep -qx 'revisión --check' "$T/ran"
}

test_an_alert_stops_before_the_password() {
  ready
  step revisión 1 $'ALERTA · 2. Procesos\n  Hay un programa de un malware conocido\n  Qué hacer: desconecta la Mac\n\nResultado: 1 alerta.'
  installs
  exits 3
  ran 'check-prereqs --clone CLON' 'revisión --check'
  says 'ALERTA · 2. Procesos' 'Qué hacer: desconecta la Mac' 'no escribas contraseñas en ella' 'Qué hacer ante una alerta'
  # La que ya vio la vigilancia.
  ready
  finished
  watch_says 1 alerta 2 known_process x 'Hay un programa conocido' detalle 'qué hacer'
  watch_now
  : > "$T/ran"
  installs
  exits 3
  ran ''
  says 'Hay una alerta sin resolver' '  - Hay un programa conocido' 'no pongas tu contraseña'
  # Y si no se puede saber, tampoco.
  print -r -- '{' > "$DATA/open.json"
  installs
  exits 3
  ran ''
  says 'No se pudo leer si hay una alerta'
  red_without_a_name
  installs
  exits 3
  ran ''
  says 'No se pudo leer si hay una alerta'
}

# La vigilancia la encuentra al arrancar: ya está instalado, y lo primero es la alerta.
test_an_alert_found_at_the_end() {
  ready
  mkdir -p "$DATA"
  watch_says 1 alerta 2 known_process x 'Hay un programa conocido' detalle 'qué hacer'
  step start 0 'Bien: la vigilancia cargó.' "sh '$T/watch'"
  step setup-user 0 $'Cómo quedó:\n  pnpm: puesto, pero todavía no protege. Actualízalo.'
  installs
  exits 3
  says '  - Hay un programa conocido' 'La versión 2.0.0 ya quedó instalada' 'Qué hacer ante una alerta' 'pnpm: puesto, pero'
  lacks 'Terminar la instalación' 'No se instaló nada'
}

# Con la vigilancia detenida nadie está mirando la Mac, aunque ya esté instalado.
test_update_with_the_watch_stopped() {
  local damage
  for damage in 'status_is_from 259200' 'status_is_from -3600' 'rm "$DATA/status.json" "$DATA/open.json"'; do
    ready
    finished
    eval "$damage"
    installs
    exits 0
    ran 'check-prereqs --clone CLON' 'revisión --check' build $SUDO 'setup-user --clone CLON' start 'instalado --finish-install' verify
  done
  ready
  finished
  status_is_from 259200
  step revisión 1 'ALERTA · 2. Procesos'
  installs
  exits 3
  ran 'check-prereqs --clone CLON' 'revisión --check'
}

# Los pasos corren como si la persona los pegara: con su PATH, que es donde están sus npm, pnpm y bun.
test_the_steps_see_what_the_person_has() {
  ready
  step setup-user 0 $'Cómo quedó:\n  npm: listo.' "print -r -- \"\$PATH \${LC_ALL-sin}\" > '$T/seen'"
  installs
  exits 0
  same "$(<"$T/seen")" "$T/bin:/usr/bin:/bin sin"
}

# MACGUARD_TEST_ROOT elige qué sudo recibe la contraseña, y otro programa la pudo dejar en la Terminal. Solo vale en la Mac
# simulada. El primer paso falla, así que aquí no corre nada más.
test_test_variables_are_ignored() {
  ready
  step check-prereqs 1 'Mal: hasta aquí' "print -r -- \"\${MACGUARD_TEST_ROOT-sin}\" > '$T/seen'"
  installs
  same "$(<"$T/seen")" "$T"
  mv "$CLONE" "$T/home/mac-code-guard"
  CLONE=$T/home/mac-code-guard
  installs
  exits 1
  same "$(<"$T/seen")" sin
}

test_stops_at_the_step_that_fails() {
  local name code text
  local -a before=('check-prereqs --clone CLON' 'revisión --check' build $SUDO 'setup-user --clone CLON' start 'verify --not-finished')
  integer last=0
  for name code text in check-prereqs 1 'Mal: no están las Command Line Tools' revisión 5 'A mac-code-guard le falta una parte' \
    build 1 'No se terminó: no compila'; do
    ready
    step $name $code "$text"
    installs
    exits 1
    ran "${(@)before[1,++last]}"
    says "$text" 'No se instaló nada'
    no_password
    [[ ! -e $INSTALLED ]]
  done
  # Después del paso de administrador ya cambió algo, y hay que decirlo.
  for name text in setup-user 'Faltan las herramientas de Apple' start 'Mal: el ícono no cargó.' verify 'Mal: falta src/x'; do
    ready
    step $name 1 "$text"
    installs
    exits 1
    says "$text" 'Quedó a medias' "zsh '$CLONE/install.zsh'"
    lacks 'No se instaló nada'
    not asks_for_the_window
  done
}

test_clone_from_another_place() {
  local address
  for address in https://github.com/otro/mac-code-guard.git "$OFFICIAL-falso" https://github.com.otro.dev/diegofcornejo/mac-code-guard ''; do
    ready
    step check-prereqs 0 "Bien: macOS 15.2."$'\n'"${address:+Nota: viene de $address}"
    installs
    exits 1
    ran 'check-prereqs --clone CLON'
    says 'no viene de' "$OFFICIAL" 'No se instaló nada'
  done
  for address in $OFFICIAL $OFFICIAL/ ssh://github.com/diegofcornejo/mac-code-guard.git github.com:diegofcornejo/mac-code-guard.git https://GitHub.com/diegofcornejo/mac-code-guard.git; do
    ready
    step check-prereqs 0 "Nota: viene de $address"
    installs
    exits 0
  done
}

# «Ojo:» no impide instalar, pero lo decide la persona.
test_warnings_are_asked() {
  local answer
  for answer in $'n\n' $'\n' $'\x04'; do
    ready
    step check-prereqs 3 "Nota: viene de $OFFICIAL"$'\nOjo: hay archivos cambiados en el clon.\nSe puede instalar, pero mira antes.'
    installs "$answer"
    exits 1
    ran 'check-prereqs --clone CLON'
    says 'Ojo: hay archivos cambiados en el clon.' '¿Seguir así? [s/N]' 'No se instaló nada'
  done
  ready
  step check-prereqs 3 "Nota: viene de $OFFICIAL"$'\nOjo: hay archivos cambiados en el clon.'
  installs $'s\n'
  exits 0
}

# Un agente, un script o alguien sin permisos de administrador: nada corre.
test_who_can_use_it() {
  ready
  person "$CLONE/install.zsh"
  exits 2
  says 'No cambió nada' docs/instalacion-con-agente.md
  ran ''
  stub id 'staff everyone'
  installs
  exits 1
  says 'no es administrador' docs/instalacion-con-agente.md
  ran ''
  stub id 'staff admin everyone'
  answering '' "$CLONE/install.zsh" --otra
  exits 2
  says 'Uso: zsh install.zsh'
  ran ''
}

test_password_that_does_not_work() {
  ready
  script sudo "echo 'sudo' >> '$T/ran'; echo 'sudo: 3 incorrect password attempts' >&2; exit 1"
  installs
  exits 1
  says '3 incorrect password attempts' 'No se instaló nada' "zsh '$CLONE/install.zsh'"
  lacks '✓ Quedó instalada'
  same "$(tail -1 "$T/ran")" sudo
  # Quedó instalado, y algo no se pudo hacer: no sigue como si nada.
  ready
  admin_installs 2.0.0 3
  installs
  exits 1
  says 'Quedó a medias' "zsh '$CLONE/install.zsh'"
  lacks 'No se instaló nada'
  same "$(tail -1 "$T/ran" | cut -c1-4)" sudo
  # Y lo que quedó tiene que ser lo de este clon.
  ready
  admin_installs 1.9.9
  installs
  exits 1
  says 'Quedó a medias'
}

# Una protección que falta no detiene nada, pero se dice al final, donde se lee.
test_protections_that_are_missing() {
  ready
  step setup-user 0 $'~/.zshrc: se agregó la línea que carga mac-code-guard.\n\nCómo quedó:\n  npm: listo.\n  pnpm: puesto, pero todavía no protege. Actualízalo.'
  installs
  exits 0
  says '~/.zshrc: se agregó la línea' 'pnpm: puesto, pero todavía no protege. Actualízalo.' 'Terminar la instalación'
  lacks '  npm: listo.'
  [[ ${OUT%%pnpm: puesto*} == *'La vigilancia está encendida'* ]]
  ready
  step setup-user 1 $'~/.npmrc: no se puede escribir.\n\nCómo quedó:\n  npm: falta algo. Arriba dice qué hacer con ~/.npmrc.'
  installs
  exits 1
  says '~/.npmrc: no se puede escribir.' 'npm: falta algo.' 'Terminar la instalación'
  grep -qx 'start ' "$T/ran"
  asks_for_the_window
}

# Actualizar con algo sin revisar: queda instalado, y se dice qué falta.
test_update_with_something_to_review() {
  ready
  finished
  step instalado 4 'Falta confirmar avisos: Cambió ~/.zshrc'
  installs
  exits 1
  says 'Falta confirmar avisos: Cambió ~/.zshrc' 'La versión 2.0.0 ya quedó instalada' 'mac-code-guard --finish-install'
  lacks 'Listo: mac-code-guard está en la versión' 'Terminar la instalación' 'Ver qué falta'  # eso solo sale la primera vez
  same "$(tail -1 "$T/ran")" 'verify '
  asks_for_the_window
  ready
  finished
  step instalado 3 'Hay una alerta: no sigas instalando.'
  step setup-user 0 $'Cómo quedó:\n  pnpm: puesto, pero todavía no protege. Actualízalo.'
  installs
  exits 3
  says 'Hay una alerta: no sigas instalando.' 'La versión 2.0.0 ya quedó instalada' 'pnpm: puesto, pero'
}

# Lo que dice después de Ctrl+C tiene que ser cierto.
test_ctrl_c() {
  local name
  local wait="printf 'espera: ' > /dev/tty; sleep 30"
  for name in check-prereqs revisión build; do
    ready
    step $name 0 x "$wait"
    installs $'\x03'
    exits 130
    says 'No se instaló nada'
    lacks 'Quedó a medias'
    no_password
  done
  ready
  script sudo "$wait"
  installs $'\x03'
  says 'No se instaló nada'
  lacks 'Quedó a medias' '✓ Quedó instalada'
  exits 130
  # install-root.zsh ya empezó a cambiar algo: no le hace caso, y termina.
  ready
  admin_installs 2.0.0
  sed -i '' "2s|^|trap '' INT; printf 'espera: ' > /dev/tty; sleep 1; |" "$T/bin/sudo"
  installs $'\x03'
  exits 130
  says 'Quedó a medias' "zsh '$CLONE/install.zsh'"
  lacks 'No se instaló nada'
  # Y si algo lo mata cuando ya cambió la carpeta, tampoco se puede decir que no instaló nada.
  ready
  finished
  script sudo "mv '$INSTALLED' '$T/old'; mkdir '$INSTALLED'; echo 2.0.0 > '$INSTALLED/VERSION'; kill -9 \$\$"
  installs
  exits 1
  says 'Quedó a medias'
  lacks 'No se instaló nada'
  for name in setup-user start verify; do
    ready
    step $name 0 x "$wait"
    installs $'\x03'
    exits 130
    says 'Quedó a medias' "zsh '$CLONE/install.zsh'"
    lacks 'No se instaló nada'
  done
  # Con la pregunta a la vista.
  ready
  step check-prereqs 3 "Nota: viene de $OFFICIAL"$'\nOjo: algo.'
  installs $'\x03'
  exits 130
  says 'No se instaló nada'
}

# El permiso lo sabe la vigilancia. Lo que solo importa si se vigila el navegador no se dice cuando está apagado.
test_what_the_watch_says() {
  source "$REPO/install/shared.zsh" 2>/dev/null || true
  ready
  step start 0 "Nota: $NO_PERMISSION_ON"
  installs
  exits 0
  says "$NO_PERMISSION_ON"
  ready
  step start 0 "Nota: $NO_PERMISSION_OFF"$'\n'"Nota: $NOT_FINISHED"
  installs
  exits 0
  lacks "$NO_PERMISSION_OFF" "$NOT_FINISHED"
}

# Con los programas de verdad: instala, y la segunda vez actualiza. El clon queda como estaba.
test_the_real_steps() {
  mac
  session
  stub sw_vers 15.2
  stub id 'staff admin everyone'
  rm -rf "$DATA" "$INSTALLED"
  print -rl -- 'TICK=1 ANSWER_LIMIT=15' > "$T/overrides.zsh"
  local tools=$SYSTEM/Library/Developer/CommandLineTools origin=$T/origin before fake
  mkdir -p "$tools/SDKs/MacOSX.sdk" "$T/home/"{Desktop,Documents,Downloads}
  ln -s /usr/bin/true "$tools/usr/bin/swiftc"
  CLONE=$T/home/clon STAGE=$T/home/Library/Caches/mac-code-guard-build/stage
  fast_clone "$origin"
  cp "$REPO/install.zsh" "$origin"
  repo "$origin" init -q -b main
  repo "$origin" add -A
  repo "$origin" commit -qm todo
  repo "$T" clone -q "$origin" "$CLONE"
  before=$(snapshot "$CLONE")
  # Solo esa respuesta cambia: el repositorio de la prueba dice que es el publicado.
  script git "case \"\$*\" in *'remote get-url origin') echo $OFFICIAL.git ;; *) exec /usr/bin/git \"\$@\" ;; esac"
  script sudo "echo \"sudo \$*\" >> '$T/sudo'; shift; cd /; exec env -i HOME='$T/home' MACGUARD_TEST_ROOT='$T' \"\$@\""
  # La vigilancia de aquí es simulada: guarda una revisión cada rato, y la línea base cuando se la piden.
  (
    repeat 1200; do
      [[ ! -e $T/stop-watch ]] || exit 0
      [[ ! -e $T/loaded/launcher ]] || sh "$T/watch" 2>/dev/null
      [[ ! -e $DATA/request-baseline ]] ||
        print -r -- 'LINEA BASE' | "$PYTHON" -I -B "$REPO/src/lib/store.py" "$DATA" write baseline.txt
      sleep 0.1
    done
  ) &
  fake=$!

  installs
  exits 0
  says 'No hay alertas.' "✓ Quedó instalada la versión $(<"$REPO/VERSION")." '✓ La vigilancia está encendida.' \
    '✓ Todo está en su lugar.' 'pulsa «Terminar la instalación»'
  lacks Mal: LAUNCHER=
  asks_for_the_window
  [[ ! -e $DATA/baseline.txt ]]  # eso lo confirma la persona
  same "$(<"$INSTALLED/COMMIT")" "$(repo "$CLONE" rev-parse HEAD)"

  print -r -- 'LINEA BASE' > "$DATA/baseline.txt"
  rm "$DATA/request-show-window"
  installs
  touch "$T/stop-watch"
  wait $fake
  exits 0
  says "Listo: mac-code-guard está en la versión $(<"$REPO/VERSION")."
  lacks Mal: 'Buscando rastros' 'Terminar la instalación'
  not asks_for_the_window
  same "$(wc -l < "$T/sudo" | tr -d ' ')" 2
  same "$(snapshot "$CLONE")" "$before"
}
