# Pruebas de install/install-root.zsh cuando algo lo corta a la mitad: un fallo, una señal o la Mac que se apaga.

source "$REPO/tests/install.zsh"

test_interrupted_install_keeps_old_version() {
  installed
  print 9.8.7 > "$STAGE/VERSION"
  chmod 0 "$STAGE/src/shell.zsh"  # la copia falla a la mitad
  refuses shell.zsh
  chmod 644 "$STAGE/src/shell.zsh"
  # Con cada señal, antes del cambio de lugar.
  local signal before=$(snapshot "$SYSTEM")
  for signal in HUP INT QUIT TERM; do
    broken_script cut.zsh '  /bin/rm -rf -- "$NEXT/launchd"' "  kill -$signal \$\$; /bin/rm -rf -- \"\$NEXT/launchd\""
    SCRIPT=$T/cut.zsh install_root
    (( CODE > 128 )) || exits 129
    unchanged "$before"
  done
  # Después no se puede: termina.
  broken_script cut.zsh '  said=$(own_list' $'  kill -INT $$; kill -TERM $$; kill -HUP $$\n  said=$(own_list'
  SCRIPT=$T/cut.zsh install_root
  exits 0
  says 'versión 9.8.7' LAUNCHER=kept
  only_ours_is_there
}

# Con una tecla apretada desde esa línea hasta el final, queda lo mismo que sin ella.
test_no_key_stops_the_change() {
  installed
  print 9.8.7 > "$STAGE/VERSION"
  notes_the_trap "$STAGE/install/install-root.zsh"
  install_root
  exits 0
  local keys wanted=$(contents "$INSTALLED") hosts=$(<"$HOSTS")
  for keys in z c q zzc; do
    print 1.2.3 > "$INSTALLED/VERSION"
    pressing $keys 100000 "$STAGE/install/install-root.zsh" "$STAGE"
    exits 0
    says 'versión 9.8.7' 'quedaron bloqueados' LAUNCHER=kept
    only_ours_is_there
    same "$(contents "$INSTALLED")" "$wanted"
    same "$(<"$HOSTS")" "$hosts"
  done
}

# Desde esa línea nadie puede contestar: si un programa pregunta algo, sigue sin respuesta en lugar de esperarla para siempre.
test_a_question_does_not_stop_the_change() {
  installed
  print 9.8.7 > "$STAGE/VERSION"
  local change='  python -c "$CHANGE_PLACE" "$NEXT"'
  broken_script asks.zsh "$change" "  /bin/cat"$'\n'"$change"
  pressing z 0 "$T/asks.zsh" "$STAGE"
  exits 0
  says 'versión 9.8.7' 'quedaron bloqueados'
  only_ours_is_there
}

# Antes de esa línea, Ctrl-C y Ctrl-\ la cancelan.
test_keys_that_cancel_before_the_change() {
  installed
  print 9.8.7 > "$STAGE/VERSION"
  broken_script early.zsh '  prepare_copy "$1"' '  : > ~/now; prepare_copy "$1"'
  local key code before=$(snapshot "$SYSTEM")
  for key code in c 130 q 131; do
    pressing $key 1 "$T/early.zsh" "$STAGE"
    exits $code
    unchanged "$before"
  done
}

# Si los permisos no quedan bien, no se instala.
test_permissions_are_checked_before_the_change() {
  installed
  chmod +a "everyone allow read,file_inherit,directory_inherit" "$SUPPORT"
  local before=$(snapshot "$SYSTEM")
  broken_script cut.zsh '/bin/chmod -R -N "$@" && ' ''
  SCRIPT=$T/cut.zsh install_root
  exits 1
  says 'los permisos de la copia no quedaron bien'
  unchanged "$before"
}

test_kept_launcher_comes_back_after_a_failure() {
  installed
  local before=$(snapshot "$SYSTEM")
  print 9.8.7 > "$STAGE/VERSION"
  broken_script cut.zsh 'elif system.renamex_np(' 'elif not os.path.exists(f"{new}/{kept}/Contents") or system.renamex_np(b"/no/existe", '
  sed -i '' 's|system.renamex_np(b"/no/existe", os.fsencode(new)|system.renamex_np(b"/no/existe"|' "$T/cut.zsh"
  SCRIPT=$T/cut.zsh install_root
  exits 1
  says 'no se pudo cambiar de lugar'
  unchanged "$before"
}

# dies_at PASO DÓNDE: una copia de install-root.zsh, en DÓNDE, que muere de golpe justo antes de ese paso. Un paso es cada
# programa que puede cambiar algo. Muere todo: también cada subshell hasta la que lo iba a correr, que si no seguiría sola.
# La cuenta va en un archivo, porque una subshell no se la puede devolver a quien la abrió.
dies_at() {
  print -r -- "step() {
  if [[ \$* != *codesign* ]]; then
    print -n x >> ${(qq)2}.steps
    if [[ \$(<${(qq)2}.steps) == ${(l:$1::x:)} ]]; then
      local pid=\$sysparams[pid] pids=()
      while (( pid != \$\$ )); do pids=(\$pid \$pids) pid=\$(/bin/ps -o ppid= -p \$pid); done
      kill -KILL \$\$ \$pids
    fi
  fi
  \"\$@\"
}
for name in /usr/bin/env /bin/{mv,rm,mkdir,rmdir,cp,chmod}; do alias \$name=\"step \$name\"; done" > "$2"
  cat "$STAGE/install/install-root.zsh" >> "$2"
}

# power_lost CASO CÓMO: instala en una copia de $SYSTEM con un programa que muere, corre el bueno y comprueba todo.
#   CASO  kept, replaced o first: con la misma lanzadora, con otra o sin nada instalado
#   CÓMO  el paso en el que muere, o el nombre de un programa
# Lo instalado nunca se pierde: la lanzadora y la lista propia siempre están en una de las dos carpetas.
power_lost() {
  local flow=$1 base=$T script=$T/$2 launcher saved
  use_mac "$base/$flow.$2"
  mkdir "$T"
  cp -cRp "$base/$flow" "$SYSTEM"
  [[ $flow != replaced ]] || STAGE=$base/other
  if [[ ! -e $script ]]; then
    script=$T/dies.zsh
    dies_at $2 "$script"
  fi
  [[ $flow == first ]] || launcher=$(inode "$INSTALLED/MacCodeGuard.app")
  SCRIPT=$script install_root
  if (( CODE == 0 )); then
    touch "$base/$flow.end"  # ya no hay más pasos
    return
  fi
  exits 137
  if [[ $flow != first ]]; then
    saved=("$INSTALLED"{,.new}/MacCodeGuard.app/Contents/_CodeSignature/CodeResources(N))
    (( $#saved ))
    saved=("$INSTALLED"{,.new}/etc/own-list(N))
    (( $#saved ))
  fi
  [[ $2 != after_swap || -d $INSTALLED/MacCodeGuard.app ]]  # lo que quedó en su lugar ya está completo
  install_root
  exits 0
  if [[ $flow == kept ]]; then
    says LAUNCHER=kept
    same "$(inode "$INSTALLED/MacCodeGuard.app")" $launcher
  fi
  only_ours_is_there
  same "$(contents "$INSTALLED")" "$(<"$base/$flow.good")"
  same "$(<"$HOSTS")" "$(<"$base/$flow.hosts")"
}

test_power_lost_at_any_step() {
  installed
  local base=$T flow how name
  local -a hows
  integer step=0
  cp -Rp "$STAGE" "$base/other"
  STAGE=$base/other
  new_app
  cp -Rp "$SYSTEM" "$base/kept"
  cp -Rp "$SYSTEM" "$base/replaced"
  cp -Rp "$SYSTEM" "$base/first"
  rm -rf "$base/first/Library/Application Support/MacCodeGuard" "$base/first/Library/LaunchAgents/$ID."*
  STAGE=$base/stage
  print 9.8.7 | tee "$base/other/VERSION" > "$STAGE/VERSION"
  for flow in kept replaced first; do
    (
      [[ $flow != replaced ]] || STAGE=$base/other
      use_mac "$base/$flow.whole"
      mkdir "$T"
      cp -Rp "$base/$flow" "$SYSTEM"
      install_root
      exits 0
      contents "$INSTALLED" > "$base/$flow.good"
      cp "$HOSTS" "$base/$flow.hosts"
    )
  done
  # Dentro del cambio de lugar: con la lanzadora ya en la versión nueva, y con el cambio ya hecho.
  local death='os.kill(os.getppid(), 9); os.kill(os.getpid(), 9)'
  broken_script before_swap 'if not os.path.lexists(current):' "$death"$'\nif not os.path.lexists(current):'
  broken_script after_swap $'elif system.renamex_np(os.fsencode(new), os.fsencode(current), RENAME_SWAP):\n    sys.exit(1)' \
    $'else:\n    system.renamex_np(os.fsencode(new), os.fsencode(current), RENAME_SWAP)\n'"$death"
  while [[ ! -e $base/kept.end || ! -e $base/replaced.end || ! -e $base/first.end ]]; do
    (( step < 100 ))
    hows=($(( ++step )) $(( ++step )) $(( ++step )))
    (( step > 3 )) || hows+=(before_swap after_swap)
    for how in $hows; do
      for flow in kept replaced first; do
        [[ ! -e $base/$flow.end ]] || continue
        # Sin && ni ||: apagarían err_exit, y solo contaría la última comprobación.
        ( power_lost $flow $how; touch "$base/$flow.$how.ok" ) > "$base/$flow.$how.out" 2>&1 &
      done
    done
    wait
  done
  for name in "$base/"*.out(N); do
    [[ -e ${name%.out}.ok ]] || { print -r -- "${name:t:r}: $(<"$name")"; return 1; }
  done
  (( step > 20 ))
  same "$(cd "$base" && print -r -- *.{before,after}_swap.ok)" \
    'first.before_swap.ok kept.before_swap.ok replaced.before_swap.ok first.after_swap.ok kept.after_swap.ok replaced.after_swap.ok'
}

# Lo que puede quedar en la otra carpeta de una instalación que se cortó.
test_leftovers() {
  installed
  local before=$(inode "$INSTALLED/MacCodeGuard.app")
  # Una copia a medias.
  cp -Rp "$STAGE" "$INSTALLED.new"
  rm -r "$INSTALLED.new/src/lib"
  touch "$LAUNCH/$ID.bar.plist.new"
  install_root
  exits 0
  says LAUNCHER=kept
  only_ours_is_there
  # La versión anterior, borrada a medias: lo suyo ya no vale.
  cp -Rp "$INSTALLED" "$INSTALLED.new"
  print 'domain viejo.com' > "$INSTALLED.new/etc/own-list"
  rm -r "$INSTALLED.new/MacCodeGuard.app/Contents/MacOS"
  install_root
  exits 0
  says LAUNCHER=kept
  grep -q mi-sitio.com "$INSTALLED/etc/own-list"
  same "$(inode "$INSTALLED/MacCodeGuard.app")" $before
  # Solo queda la otra carpeta: esa es la versión instalada, también si la de ahora no se puede instalar.
  mv "$INSTALLED" "$INSTALLED.new"
  mv "$STAGE/VERSION" "$T"
  install_root
  exits 1
  only_ours_is_there
  same "$(inode "$INSTALLED/MacCodeGuard.app")" $before
  mv "$T/VERSION" "$STAGE"
  mv "$INSTALLED" "$INSTALLED.new"
  install_root
  exits 0
  says LAUNCHER=kept
  same "$(inode "$INSTALLED/MacCodeGuard.app")" $before
  grep -q mi-sitio.com "$INSTALLED/etc/own-list"
  only_ours_is_there
}

# Lo que hay en la otra carpeta solo sirve si es de esa misma versión y ya se había revisado.
test_leftovers_that_cannot_be_trusted() {
  installed
  # La lanzadora de otra versión.
  cp -Rp "$INSTALLED" "$INSTALLED.new"
  print -r -- ${(l:64::c:)} > "$INSTALLED.new/MacCodeGuard.srchash"
  rm -r "$INSTALLED/MacCodeGuard.app"
  install_root
  exits 0
  says LAUNCHER=replaced
  only_ours_is_there
  # Una copia sin revisar.
  cp -Rp "$STAGE" "$INSTALLED.new"
  rm -r "$INSTALLED/MacCodeGuard.app"
  install_root
  exits 0
  says LAUNCHER=replaced
  only_ours_is_there
  # Igual, y no hay otra.
  rm -r "$INSTALLED"
  cp -Rp "$STAGE" "$INSTALLED.new"
  rm "$STAGE/VERSION"
  install_root
  exits 1
  [[ ! -e $INSTALLED && ! -e $INSTALLED.new ]]
}
