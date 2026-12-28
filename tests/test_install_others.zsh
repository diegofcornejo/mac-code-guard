# Pruebas de install/install-root.zsh con lo que otro programa pudo dejar en las carpetas del sistema, mientras alguna le
# permitía escribir. Arreglar el permiso no lo hace nuestro.

source "$REPO/tests/install.zsh"

# planted: mientras $SUPPORT dejaba escribir a otros, un programa dejó ahí una versión falsa. Ya no deja.
planted() {
  mkdir -p "$INSTALLED.new/"{etc,lib}
  print -r -- "$APPLE_PYTHON" > "$INSTALLED.new/etc/python"
  print 'print falso' | tee "$INSTALLED.new/mac-code-guard.zsh" "$INSTALLED.new/lib/common.zsh" > "$INSTALLED.new/shell.zsh"
  chmod -R go+w "$INSTALLED.new"
}

test_a_planted_folder_is_never_the_installed_one() {
  mac
  stage
  mv "$STAGE/VERSION" "$T"
  planted
  install_root
  exits 1
  says 'No se instaló nada'
  [[ ! -e $INSTALLED && ! -e $INSTALLED.new ]]
  mv "$T/VERSION" "$STAGE"
  # Mientras instala, ese programa pone un enlace donde pueda, y root no lo sigue.
  print solo-lo-lee-root > "$T/de-root"
  broken_script race.zsh '  /bin/rm -rf -- "$NEXT/launchd"' '  [[ $(/usr/bin/stat -f %Lp "$ROOT_DIR/etc" 2>/dev/null) != *[2367] ]] || ln -s "$HOME/../de-root" "$ROOT_DIR/etc/own-list"
  /bin/rm -rf -- "$NEXT/launchd"'
  planted
  SCRIPT=$T/race.zsh install_root
  exits 0
  only_ours_is_there
  not grep -r solo-lo-lee-root "$SYSTEM"
  # Basta con que se pueda cambiar una sola cosa.
  local damage
  for damage in 'chmod o+w "$INSTALLED.new/lib/checks.zsh"' 'chmod +a "everyone allow write" "$INSTALLED.new/VERSION"' \
    'ln -s "$T/de-root" "$INSTALLED.new/lib/x"'; do
    mv "$INSTALLED" "$INSTALLED.new"
    eval "$damage"
    mv "$STAGE/VERSION" "$T"
    install_root
    exits 1
    [[ ! -e $INSTALLED && ! -e $INSTALLED.new ]]
    mv "$T/VERSION" "$STAGE"
    install_root
    exits 0
  done
}

# La lanzadora de una carpeta que otro pudo cambiar no se usa, aunque ella esté bien: se da otra vez el permiso.
test_launcher_of_a_planted_folder_is_not_kept() {
  installed
  cp -Rp "$INSTALLED" "$INSTALLED.new"
  chmod g+w "$INSTALLED.new/VERSION"
  rm -r "$INSTALLED/MacCodeGuard.app"
  install_root
  exits 0
  says LAUNCHER=replaced
  only_ours_is_there
}

# Con los permisos arreglados, lo de otro sigue siendo de otro. El grupo de una carpeta de macOS no se toca.
test_folder_of_another_person() {
  installed
  broken_script other.zsh '[[ -z $SYS ]] || OWNER=$EUID' 'OWNER=1'
  SCRIPT=$T/other.zsh refuses "«$SYSTEM/» no es de root" "sudo -k /usr/sbin/chown root '$SYSTEM/'."
  # Darle a root un Python ajeno sería correrlo como root: ese se quita.
  broken_script other.zsh 'elif (( info[uid] != OWNER )); then' 'elif [[ $place == *3.9 ]]; then'
  SCRIPT=$T/other.zsh refuses 'no es de root' "/bin/rm -rf '$SYSTEM/Library/Developer/CommandLineTools'" 'xcode-select --install'
  lacks chown
  # Un enlace no tiene arreglo que mostrar, y menos uno que venga de afuera.
  mv "$LAUNCH" "$T"
  ln -s "$T/LaunchAgents" "$LAUNCH"
  CODE=0
  OUT=$(env -i HOME="$T/home" MACGUARD_TEST_ROOT="$T" REPAIR=ajeno /bin/zsh -f "$STAGE/install/install-root.zsh" "$STAGE" 2>&1) || CODE=$?
  exits 1
  says "«$LAUNCH» es un enlace"
  lacks ajeno
}

# Un nombre fijo junto a la carpeta instalada solo se usa si es de root y no es un enlace.
test_a_lock_of_another_is_not_used() {
  installed
  local lock=$INSTALLED.lock damage before
  for damage in 'ln -s "$T/nuevo" "$lock"' 'ln -s "$HOSTS" "$lock"' ': > "$lock"; chmod o+w "$lock"' 'mkdir "$lock"'; do
    eval "$damage"
    before=$(snapshot "$SYSTEM")
    refuses "sudo -k /bin/rm -rf '$lock'"
    uninstall_root
    exits 1
    says 'No se quitó nada' "sudo -k /bin/rm -rf '$lock'"
    unchanged "$before"
    [[ ! -e $T/nuevo ]]
    rm -rf "$lock"
  done
  ln -s "$T/nuevo" "$INSTALLED/etc/enlace"
  mv "$INSTALLED/etc/own-list.lock" "$T"
  mv "$INSTALLED/etc/enlace" "$INSTALLED/etc/own-list.lock"
  refuses "sudo -k /bin/rm -rf '$INSTALLED/etc/own-list.lock'"
  [[ ! -e $T/nuevo ]]
  rm "$INSTALLED/etc/own-list.lock"
  install_root
  exits 0
}
