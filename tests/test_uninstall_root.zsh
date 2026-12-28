# Pruebas de install/uninstall-root.zsh, que corre como administrador: aquí, sobre una Mac simulada.

source "$REPO/tests/install.zsh"

test_root_never_follows_a_link() {
  installed
  mkdir "$T/ajena"
  print x > "$T/ajena/x"
  mv "$INSTALLED" "$T/instalada"
  ln -s "$T/ajena" "$INSTALLED"
  ln -s "$T/ajena" "$INSTALLED.new"
  ln -sf "$T/ajena/x" "$LAUNCH/$ID.bar.plist"
  SCRIPT=$T/instalada/install/uninstall-root.zsh uninstall_root
  exits 0
  same "$(<"$T/ajena/x")" x
  same "$(cd "$SUPPORT" && print -r -- *(DN))" 'Otra App'
  same "$(cd "$LAUNCH" && print -r -- *(DN))" zz.otra.plist
}

# Lo que se usa al lado de la carpeta instalada también tiene que ser de root.
test_root_does_not_use_what_another_left() {
  installed
  local place before
  for place in "$INSTALLED.lock" "$INSTALLED.uninstall" "$INSTALLED.uninstall.lock"; do
    ln -s "$T/nuevo" "$place"
    before=$(snapshot "$SYSTEM")
    uninstall_root
    exits 1
    says 'No se quitó nada' "sudo -k /bin/rm -rf '$place'"
    unchanged "$before"
    [[ ! -e $T/nuevo ]]
    rm "$place"
  done
  touch "$INSTALLED.uninstall.lock"  # olvidado por una que se cortó
  uninstall_root
  exits 0
  same "$(cd "$SUPPORT" && print -r -- *(DN))" 'Otra App'
}

test_root_takes_the_commit_away() {
  mac
  stage
  print -r -- $A_COMMIT > "$STAGE/COMMIT"
  install_root
  exits 0
  [[ -f $INSTALLED/COMMIT ]]
  uninstall_root
  exits 0
  same "$(cd "$SUPPORT" && print -r -- *(DN))" 'Otra App'
}

test_root_stops_if_hosts_cannot_be_changed() {
  installed
  sed -i '' '/^# mac-code-guard fin/d' "$HOSTS"
  local before=$(snapshot "$SYSTEM")
  uninstall_root
  exits 1
  says 'No se quitó nada' 'sigue ahí' 'no están completas'
  unchanged "$before"
}

test_root_stops_if_others_can_change_the_folders() {
  installed
  local before
  chmod g+w "$SUPPORT"
  before=$(snapshot "$SYSTEM")
  uninstall_root
  exits 1
  says 'No se quitó nada' "chmod go-w '$SUPPORT'"
  unchanged "$before"
}

test_root_without_apple_tools() {
  installed
  mv "$APPLE_PYTHON" "$T"
  uninstall_root
  exits 1
  says 'No se quitó nada' xcode-select
  sed -i '' '/mac-code-guard inicio/,/mac-code-guard fin/d' "$HOSTS"  # sin bloqueo no hace falta Python
  uninstall_root
  exits 0
  same "$(cd "$SUPPORT" && print -r -- *(DN))" 'Otra App'
}

test_root_damaged_own_list() {
  installed
  print hola > "$INSTALLED/etc/own-list"
  uninstall_root
  exits 0
  not grep -q mi-sitio "$HOSTS"
}

test_root_says_what_it_could_not_remove() {
  installed
  chflags uchg "$INSTALLED/VERSION"
  uninstall_root
  chflags nouchg "$INSTALLED/VERSION"
  exits 1
  says 'No se pudo quitar' "«$INSTALLED»"
  SCRIPT=$REPO/install/uninstall-root.zsh uninstall_root
  exits 0
}

test_root_sees_that_it_is_still_open() {
  installed
  local app=$INSTALLED/MacCodeGuardBar.app/Contents/MacOS/MacCodeGuardBar
  cp /bin/sleep "$app"
  codesign -f -s - "$app" 2>/dev/null
  "$app" 60 &
  local open=$!
  uninstall_root
  kill $open
  exits 3
  says 'todavía tiene abierta'
  [[ ! -e $INSTALLED ]]
}

test_root_is_not_stopped_by_a_key() {
  installed
  local keys
  for keys in z c q zzc; do
    install_root
    notes_the_trap "$INSTALLED/install/"*-root.zsh
    pressing $keys 100000 "$INSTALLED/install/uninstall-root.zsh"
    exits 0
    says 'ya no están el bloqueo de dominios'
    same "$(cd "$SUPPORT" && print -r -- *(DN))" 'Otra App'
    same "$(cd "$LAUNCH" && print -r -- *(DN))" zz.otra.plist
    not grep -q mac-code-guard "$HOSTS"
  done
}

test_root_wrong_use() {
  installed
  local before=$(snapshot "$SYSTEM")
  uninstall_root x
  exits 2
  says 'Uso: sudo -k'
  CODE=0
  OUT=$(env -i /bin/zsh -f "$INSTALLED/install/uninstall-root.zsh" 2>&1) || CODE=$?
  exits 1
  says 'es del administrador'
  rm "$INSTALLED/install/install-root.zsh"
  uninstall_root
  exits 1
  says 'le falta una parte'
  cp "$REPO/install/install-root.zsh" "$INSTALLED/install"
}
