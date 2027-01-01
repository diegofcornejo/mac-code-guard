# Pruebas de install/install-root.zsh, que corre como administrador: aquí, sobre una Mac simulada y sin chown.

source "$REPO/tests/install.zsh"

test_install_layout_and_modes() {
  mac
  stage
  # Nada de esto llega a lo instalado.
  chmod 777 "$STAGE/VERSION" "$STAGE/src/lib"
  chmod 4755 "$STAGE/src/mac-code-guard.zsh"
  chmod +a "everyone allow write" "$STAGE/src/shell.zsh"
  chflags hidden "$STAGE/src/own-list.zsh"
  xattr -w com.apple.quarantine x "$STAGE/src/check-update.zsh"
  chmod +a "everyone allow read,file_inherit,directory_inherit" "$SUPPORT"  # lo heredaría la carpeta nueva
  install_root
  exits 0
  says 'Quedó instalada la versión' 'quedaron bloqueados' 'si quieres vigilar tu navegador' 'Recomendaciones' LAUNCHER=replaced
  only_ours_is_there
  same "$(cd "$INSTALLED" && LC_ALL=C && print -r -- *(DN) etc/*(DN))" "MacCodeGuard.app MacCodeGuard.srchash \
MacCodeGuardBar.app MacCodeGuardBar.srchash VERSION apply-lists.zsh check-update.zsh clone-guard.zsh etc install lib \
mac-code-guard.zsh npm-guard own-list.zsh repos restart-bar.zsh shell.zsh wait-days.zsh etc/own-list.lock etc/python"
  same "$(<"$INSTALLED/etc/python")" "$APPLE_PYTHON"
  local name
  for name in lib npm-guard repos apply-lists.zsh check-update.zsh clone-guard.zsh own-list.zsh mac-code-guard.zsh \
    restart-bar.zsh shell.zsh wait-days.zsh; do
    diff -r "$REPO/src/$name" "$INSTALLED/$name"
  done
  diff -r -x build.zsh "$REPO/install" "$INSTALLED/install"  # el compilador es simulado
  for name in launcher bar update; do
    cmp "$REPO/launchd/$name.plist" "$LAUNCH/$ID.$name.plist"
    same "$(/usr/bin/stat -f %Sp "$LAUNCH/$ID.$name.plist")" '-rw-r--r--'
  done
  for name in MacCodeGuard MacCodeGuardBar; do codesign --verify --strict "$INSTALLED/$name.app"; done
  same "$(/usr/bin/find "$INSTALLED" "$LAUNCH/$ID."* '(' -perm +7022 -o -acl -o -flags +hidden -o ! '(' -type f -o -type d ')' \
    -o -type d ! -perm 755 -o -type f ! '(' -perm 755 -o -perm 644 ')' ')' ! -name own-list.lock)" ''
  not xattr -p com.apple.quarantine "$INSTALLED/check-update.zsh" 2>/dev/null
}

test_reinstall_keeps_launcher() {
  mac
  stage
  install_root
  exits 0
  local app=$INSTALLED/MacCodeGuard.app
  local before="$(inode "$app") $(inode "$app/Contents/MacOS/MacCodeGuard")"
  print 9.8.7 > "$STAGE/VERSION"
  print '# nuevo' >> "$STAGE/src/lib/checks.zsh"
  rm "$STAGE/src/lib/redact.py"
  install_root
  exits 0
  says 'versión 9.8.7' LAUNCHER=kept 'lo conserva'
  same "$(inode "$app") $(inode "$app/Contents/MacOS/MacCodeGuard")" "$before"
  same "$(<"$INSTALLED/VERSION")" 9.8.7
  cmp "$STAGE/src/lib/checks.zsh" "$INSTALLED/lib/checks.zsh"
  [[ ! -e $INSTALLED/lib/redact.py ]]  # lo que ya no trae la versión nueva se va
  only_ours_is_there
}

# El commit es un dato de quien compiló: puede faltar, y entonces no queda el de la versión de antes.
test_commit_is_installed_only_if_there_is_one() {
  mac
  stage
  local mark
  for mark in '' -dirty; do
    print -r -- "$A_COMMIT$mark" > "$STAGE/COMMIT"
    chmod 777 "$STAGE/COMMIT"
    install_root
    exits 0
    cmp "$STAGE/COMMIT" "$INSTALLED/COMMIT"
    only_ours_is_there
  done
  same "$(/usr/bin/find "$INSTALLED/COMMIT" -perm +022)" ''
  rm "$STAGE/COMMIT"
  install_root
  exits 0
  says LAUNCHER=kept
  [[ ! -e $INSTALLED/COMMIT && ! -L $INSTALLED/COMMIT ]]
}

test_changed_launcher_is_replaced() {
  installed
  local before=$(inode "$INSTALLED/MacCodeGuard.app")
  new_app
  install_root
  exits 0
  says LAUNCHER=replaced 'si quieres vigilar tu navegador'
  not same "$(inode "$INSTALLED/MacCodeGuard.app")" "$before"
  diff -r "$STAGE/MacCodeGuard.app" "$INSTALLED/MacCodeGuard.app"
  cmp "$STAGE/MacCodeGuard.srchash" "$INSTALLED/MacCodeGuard.srchash"
  only_ours_is_there
}

# Con el mismo .srchash, pero la app instalada ya no es la que se compiló.
test_damaged_launcher_is_replaced() {
  installed
  local app=$INSTALLED/MacCodeGuard.app damage
  for damage in "print x >> '$app/Contents/MacOS/MacCodeGuard'" "chmod g+w '$app/Contents'" \
    "chmod +a 'everyone allow write' '$app/Contents/Info.plist'" "rm -r '$app'" "ln -s /bin/ls '$app/Contents/x'" \
    "codesign -f -s - -o runtime -i com.otra '$app' 2>&1" "codesign -f -s - -i $ID.launcher '$app' 2>&1" \
    "rm '$INSTALLED/MacCodeGuard.srchash'"; do
    eval "$damage"
    install_root
    says LAUNCHER=replaced
    diff -r "$STAGE/MacCodeGuard.app" "$app"
    install_root
    says LAUNCHER=kept
  done
}

test_hosts_block_added_once() {
  mac
  stage
  local before=$(<"$HOSTS") inside
  install_root
  install_root
  exits 0
  same "$(grep -c '^# mac-code-guard inicio' "$HOSTS")" 1
  same "$(sed '/^# mac-code-guard inicio/,/^# mac-code-guard fin/d' "$HOSTS")" "$before"
  source "$REPO/src/lib/indicators.zsh"
  for inside in ${=C2_DOMAINS}; do grep -qxF "0.0.0.0 $inside" "$HOSTS"; done
}

test_reinstall_keeps_own_list() {
  mac
  stage
  install_root
  printf 'domain mi-sitio.com\nfile .config/alias.zsh\n' > "$INSTALLED/etc/own-list"
  local before=$(/usr/bin/shasum < "$INSTALLED/etc/own-list")
  install_root
  exits 0
  same "$(/usr/bin/shasum < "$INSTALLED/etc/own-list")" "$before"
  grep -qxF '0.0.0.0 mi-sitio.com' "$HOSTS"
}

test_damaged_own_list_does_not_stop_install() {
  installed
  printf 'domain mi-sitio.com\nesto no es nada\0' > "$INSTALLED/etc/own-list"
  local before=$(/usr/bin/shasum < "$INSTALLED/etc/own-list")
  print 9.8.7 > "$STAGE/VERSION"
  install_root
  exits 0
  says 'versión 9.8.7' 'Algo falta en el bloqueo' 'tu lista' LAUNCHER=kept
  same "$(/usr/bin/shasum < "$INSTALLED/etc/own-list")" "$before"
  grep -qxF '0.0.0.0 mi-sitio.com' "$HOSTS"  # lo que ya bloqueaba
  only_ours_is_there
}

test_reinstall_keeps_the_chosen_wait() {
  installed
  [[ ! -e $INSTALLED/etc/wait-days ]]  # nadie eligió: así está también quien actualiza desde la 1.1.0
  local text
  for text in 3 'dañado'; do
    print -r -- $text > "$INSTALLED/etc/wait-days"
    install_root
    exits 0
    same "$(<"$INSTALLED/etc/wait-days")" $text
    same "$(/usr/bin/stat -f %Lp "$INSTALLED/etc/wait-days")" 644
    grep -qxF '0.0.0.0 mi-sitio.com' "$HOSTS"
    only_ours_is_there
  done
}

test_reinstall_keeps_the_updated_lists() {
  installed
  mkdir -p "$INSTALLED/etc/lists"
  local name
  for name in known.txt pass_through.txt suffixes.txt shared_hosting.txt rdap.txt; do
    print -r -- "# $name" > "$INSTALLED/etc/lists/$name"
  done
  print -r -- '{"version":1}' > "$INSTALLED/etc/lists.json"
  local before="$(cd "$INSTALLED/etc" && /usr/bin/find lists lists.json -type f -exec /usr/bin/shasum '{}' + | sort)"
  install_root
  exits 0
  same "$(cd "$INSTALLED/etc" && /usr/bin/find lists lists.json -type f -exec /usr/bin/shasum '{}' + | sort)" "$before"
  same "$(/usr/bin/stat -f %Lp "$INSTALLED/etc/lists")" 755
  same "$(/usr/bin/stat -f %Lp "$INSTALLED/etc/lists.json")" 644
  for name in known.txt pass_through.txt suffixes.txt shared_hosting.txt rdap.txt; do
    same "$(/usr/bin/stat -f %Lp "$INSTALLED/etc/lists/$name")" 644
  done
  only_ours_is_there
}

test_a_new_install_keeps_the_updated_lists() {
  mac
  stage
  mkdir -p "$INSTALLED/etc/lists"
  print -r -- 'solo-actualizado.example' > "$INSTALLED/etc/lists/known.txt"
  print -r -- '{"version":1}' > "$INSTALLED/etc/lists.json"
  install_root
  exits 0
  same "$(<"$INSTALLED/etc/lists/known.txt")" 'solo-actualizado.example'
  same "$(<"$INSTALLED/etc/lists.json")" '{"version":1}'
  same "$(/usr/bin/stat -f %Lp "$INSTALLED/etc/lists/known.txt")" 644
  only_ours_is_there
}

test_only_root_can_change_the_updated_lists() {
  installed
  mkdir -p "$INSTALLED/etc/lists"
  print -r -- 'solo-actualizado.example' > "$INSTALLED/etc/lists/known.txt"
  print -r -- '{"version":1}' > "$INSTALLED/etc/lists.json"
  install_root
  exits 0
  local change undo said
  for change undo said in \
    'chmod g+w "$INSTALLED/etc/lists"' 'chmod g-w "$INSTALLED/etc/lists"' "chmod go-w '$INSTALLED/etc/lists'" \
    'mv "$INSTALLED/etc/lists" "$T/lists"; ln -s "$T/lists" "$INSTALLED/etc/lists"' \
      'rm "$INSTALLED/etc/lists"; mv "$T/lists" "$INSTALLED/etc/lists"' 'es un enlace' \
    'rm -r "$INSTALLED/etc/lists"; print x > "$INSTALLED/etc/lists"' \
      'rm "$INSTALLED/etc/lists"; mkdir -p "$INSTALLED/etc/lists"; print -r -- "solo-actualizado.example" > "$INSTALLED/etc/lists/known.txt"' \
      'no es una carpeta' \
    'print x > "$INSTALLED/etc/lists/otra.txt"' 'rm "$INSTALLED/etc/lists/otra.txt"' 'no es una de las cinco listas' \
    'print x > "$INSTALLED/etc/lists/.oculta"' 'rm "$INSTALLED/etc/lists/.oculta"' 'no es una de las cinco listas' \
    'mkdir "$INSTALLED/etc/lists/otra.txt"' 'rmdir "$INSTALLED/etc/lists/otra.txt"' 'no es una de las cinco listas' \
    'mv "$INSTALLED/etc/lists/known.txt" "$T/known"; mkdir "$INSTALLED/etc/lists/known.txt"' \
      'rmdir "$INSTALLED/etc/lists/known.txt"; mv "$T/known" "$INSTALLED/etc/lists/known.txt"' 'no es un archivo normal' \
    'print 1 > "$T/uno"; mv "$INSTALLED/etc/lists/known.txt" "$T/known"; ln -s "$T/uno" "$INSTALLED/etc/lists/known.txt"' \
      'rm "$T/uno" "$INSTALLED/etc/lists/known.txt"; mv "$T/known" "$INSTALLED/etc/lists/known.txt"' 'es un enlace' \
    'chmod o+w "$INSTALLED/etc/lists/known.txt"' 'chmod go-w "$INSTALLED/etc/lists/known.txt"' \
      "chmod go-w '$INSTALLED/etc/lists/known.txt'" \
    'print 1 > uno2; mv "$INSTALLED/etc/lists.json" "$T/json"; ln -s "$SYSTEM/uno2" "$INSTALLED/etc/lists.json"' \
      'rm uno2 "$INSTALLED/etc/lists.json"; mv "$T/json" "$INSTALLED/etc/lists.json"' 'es un enlace' \
    'chmod o+w "$INSTALLED/etc/lists.json"' 'chmod go-w "$INSTALLED/etc/lists.json"' \
      "chmod go-w '$INSTALLED/etc/lists.json'" \
    'mv "$INSTALLED/etc/lists.json" "$T/json"; mkdir "$INSTALLED/etc/lists.json"' \
      'rmdir "$INSTALLED/etc/lists.json"; mv "$T/json" "$INSTALLED/etc/lists.json"' 'lists.json no es un archivo normal'
  do
    (cd "$SYSTEM" && eval "$change")
    refuses "$said"
    (cd "$SYSTEM" && eval "$undo")
  done
  install_root
  exits 0
}

# sign_again: la firma otra vez, con lo que tenga adentro. Cualquier programa puede hacerlo.
sign_again() { codesign -f -s - -o runtime -i $ID.launcher MacCodeGuard.app 2>/dev/null; }

# Lo que cualquier programa de la persona pudo cambiar entre compilar y la contraseña. En una app, codesign no mira .DS_Store
# ni PkgInfo.
test_stage_that_is_not_what_was_built() {
  local change said wrong_commit='el archivo COMMIT está mal escrito. Compila otra vez.'
  installed
  for change said in \
    'ln -s /etc/passwd src/x' 'src/x' \
    'rm src/shell.zsh; ln -s /etc/passwd src/shell.zsh' 'src/shell.zsh' \
    'mv src/shell.zsh "$T"; ln -s "$T/shell.zsh" src/shell.zsh' 'es un enlace' \
    'mv src/lib "$T"; ln -s "$T/lib" src/lib' 'es un enlace' \
    'rm -r src; ln -s /tmp src' src \
    'mkfifo src/lib/x' 'src/lib/x' \
    'ln VERSION src/x' 'no es un archivo normal' \
    'mkdir src/etc' 'a src/ le sobra algo' \
    'mkdir src/ETC' 'a src/ le sobra algo' \
    'print "esto no es un commit" > src/COMMIT' 'a src/ le sobra algo' \
    'mkdir src/COMMIT; print x > src/COMMIT/x' 'a src/ le sobra algo' \
    'print $A_COMMIT > src/COMMIT' 'a src/ le sobra algo' \
    'print $A_COMMIT > src/commit' 'a src/ le sobra algo' \
    'mkdir src/install' src/ \
    'touch x' sobra \
    'touch .x' sobra \
    'rm -r launchd' 'la carpeta que dejó build.zsh no sirve: le falta launchd. Compila otra vez.' \
    'mkdir src/lib/__pycache__; touch src/lib/__pycache__/store.cpython-39.pyc' 'tiene Python compilado' \
    'mkdir src/lib/__PyCache__' 'tiene Python compilado' \
    'touch install/state.pyc' "Python compilado, 'install/state.pyc'" \
    'touch src/npm-guard/x.PYC' 'tiene Python compilado' \
    'rm src/wait-days.zsh' wait-days.zsh \
    'rm src/restart-bar.zsh' restart-bar.zsh \
    'rm src/lib/wait_days.py' wait_days.py \
    'rm src/lib/browser_watch.py' browser_watch.py \
    'rm src/lib/npm_guard_state.py' npm_guard_state.py \
    'rm src/lib/own_list.py' own_list.py \
    'rm src/lib/config_readers.py' config_readers.py \
    'rm src/lib/lists_store.py' lists_store.py \
    'rm src/lib/list_update.py' list_update.py \
    'rm src/lib/lists_state.py' lists_state.py \
    'rm src/lib/lists_info.py' lists_info.py \
    'rm src/apply-lists.zsh' apply-lists.zsh \
    'rm src/repos/data/lists.json' lists.json \
    'rm src/npm-guard/allow_list.py' allow_list.py \
    'rm src/npm-guard/in_force.py' in_force.py \
    'rm src/npm-guard/workspaces.py' workspaces.py \
    'rm src/npm-guard/yarn.py' yarn.py \
    'rm src/npm-guard/yarn_run.py' yarn_run.py \
    'rm src/npm-guard/yarn_order.py' yarn_order.py \
    'rm src/npm-guard/yarn_plan.py' yarn_plan.py \
    'rm src/npm-guard/yarn_own.py' yarn_own.py \
    'rm src/npm-guard/yarn_brings.py' yarn_brings.py \
    'rm src/npm-guard/yarn_after.py' yarn_after.py \
    'rm src/npm-guard/yarn_scripts.py' yarn_scripts.py \
    'rm src/npm-guard/yarn_installed.py' yarn_installed.py \
    'rm src/npm-guard/yarn_published.py' yarn_published.py \
    'rm src/npm-guard/yarn_project.py' yarn_project.py \
    'rm src/npm-guard/filter.py' filter.py \
    'rm src/npm-guard/yaml_text.py' yaml_text.py \
    'rm src/npm-guard/project.py' project.py \
    'rm src/npm-guard/script_words.py' script_words.py \
    'rm src/npm-guard/seals.py' seals.py \
    'rm src/npm-guard/trusted.py' trusted.py \
    'rm src/npm-guard/lockfiles.py' lockfiles.py \
    'rm src/npm-guard/asked.py' asked.py \
    'rm src/npm-guard/answers.py' answers.py \
    'rm src/npm-guard/specs.py' specs.py \
    'rm src/npm-guard/options.py' options.py \
    'rm src/lib/store.py' store.py \
    'rm src/lib/download.py' download.py \
    'rm src/lib/tasks.py' tasks.py \
    'rm src/lib/advice.py' advice.py \
    'rm install/uninstall-root.zsh' uninstall-root.zsh \
    'rm install/uninstall.command' uninstall.command \
    'rm install/update.command' update.command \
    'chmod 0 src/shell.zsh' 'src/shell.zsh' \
    'print hola > VERSION' VERSION \
    'print hola > MacCodeGuardBar.srchash' srchash \
    'print ${A_COMMIT}a > COMMIT' "$wrong_commit" \
    'print ${A_COMMIT%?} > COMMIT' "$wrong_commit" \
    'print ${(U)A_COMMIT} > COMMIT' "$wrong_commit" \
    'print $A_COMMIT-DIRTY > COMMIT' "$wrong_commit" \
    'print $A_COMMIT-dirty-dirty > COMMIT' "$wrong_commit" \
    'print -l $A_COMMIT $A_COMMIT > COMMIT' "$wrong_commit" \
    'print $A_COMMIT"\n\n\n\n\n\n" > COMMIT' "$wrong_commit" \
    'print " $A_COMMIT" > COMMIT' "$wrong_commit" \
    'print $A_COMMIT"\0" > COMMIT' "$wrong_commit" \
    'print -n $A_COMMIT > COMMIT' "$wrong_commit" \
    ': > COMMIT' "$wrong_commit" \
    'mkdir COMMIT' "$wrong_commit" \
    'print $A_COMMIT > "$T/commit"; ln -s "$T/commit" COMMIT' "'COMMIT' es un enlace" \
    'print $A_COMMIT > commit' "le sobra 'commit'" \
    'print x >> MacCodeGuard.app/Contents/MacOS/MacCodeGuard' 'MacCodeGuard.app no está firmada' \
    'touch MacCodeGuardBar.app/Contents/x' 'MacCodeGuardBar.app no está firmada' \
    'touch MacCodeGuard.app/Contents/Resources/x' 'MacCodeGuard.app no está firmada' \
    'print x >> MacCodeGuardBar.app/Contents/Resources/AppIcon.icns' 'MacCodeGuardBar.app no está firmada' \
    'rm MacCodeGuard.app/Contents/Resources/AppIcon.icns' 'MacCodeGuard.app no está firmada' \
    'print x > MacCodeGuard.app/Contents/Resources/.DS_Store' 'MacCodeGuard.app no tiene los archivos' \
    'print x > MacCodeGuardBar.app/Contents/PkgInfo' 'MacCodeGuardBar.app no tiene los archivos' \
    'touch MacCodeGuard.app/Contents/Resources/x; sign_again' 'MacCodeGuard.app no tiene los archivos' \
    'rm MacCodeGuard.app/Contents/Resources/AppIcon.icns; sign_again' 'MacCodeGuard.app no tiene los archivos' \
    'cd MacCodeGuard.app/Contents/Resources; rm AppIcon.icns; mkdir AppIcon.icns; cd ../../..; sign_again' \
    'MacCodeGuard.app no tiene los archivos' \
    'codesign -f -s - -o runtime -i com.otra MacCodeGuard.app 2>&1' 'no está firmada' \
    'codesign -f -s - -i '$ID'.bar MacCodeGuardBar.app 2>&1' 'no está firmada' \
    'cp launchd/bar.plist launchd/launcher.plist' agentes \
    'plutil -replace ProgramArguments.0 -string /bin/sh launchd/bar.plist' agentes \
    'plutil -replace Program -string /bin/sh launchd/bar.plist' agentes \
    'mkdir src/muchos; touch src/muchos/{1..2000}' 'demasiados archivos' \
    'sed -i "" "s/64 \* 1024 \* 1024/1000/" install/install-root.zsh' 'demasiados bytes' \
    'sed -i "" "s/fstat(stage).st_uid/& + 1/" install/install-root.zsh' 'es de otra persona'
  do
    stage
    (cd "$STAGE" && eval "$change")
    refuses "$said"
  done
  mac
  stage
  print hola > "$STAGE/VERSION"
  refuses VERSION
}

test_only_root_can_change_the_folders() {
  local change undo said
  installed
  for change undo said in \
    'chmod g+w "$SUPPORT"' 'chmod g-w "$SUPPORT"' "chmod go-w '$SUPPORT'" \
    'chmod o+w Library' 'chmod o-w Library' "chmod go-w '$SYSTEM/Library'" \
    'chmod +a "everyone allow add_file" etc' 'chmod -N etc' "chmod -N '$SYSTEM/etc'" \
    'chmod g+w "$LAUNCH"' 'chmod g-w "$LAUNCH"' LaunchAgents \
    'mv "$LAUNCH" otra; ln -s "$SYSTEM/otra" "$LAUNCH"' 'rm "$LAUNCH"; mv otra "$LAUNCH"' 'es un enlace' \
    'mv "$INSTALLED" otra; ln -s "$SYSTEM/otra" "$INSTALLED"' 'rm "$INSTALLED"; mv otra "$INSTALLED"' 'es un enlace' \
    'chmod g+w "$APPLE_PYTHON"' 'chmod g-w "$APPLE_PYTHON"' "python3.9» deja que otros" \
    'chmod g+w "${APPLE_PYTHON:h:h}"' 'chmod g-w "${APPLE_PYTHON:h:h}"' "sudo -k /bin/rm -rf '$SYSTEM/Library/Developer/CommandLineTools'" \
    'chmod g+w Library/Developer' 'chmod g-w Library/Developer' "chmod go-w '$SYSTEM/Library/Developer'" \
    'chmod g+w "$INSTALLED/etc"' 'chmod g-w "$INSTALLED/etc"' "chmod go-w '$INSTALLED/etc'" \
    'mv "$APPLE_PYTHON" x' 'mv x "$APPLE_PYTHON"' xcode-select \
    'mv "$APPLE_PYTHON" y; old_python' 'mv y "$APPLE_PYTHON"' 'muy viejo' \
    'mkdir otra; mv "$INSTALLED/etc/own-list" otra; ln -s "$SYSTEM/otra/own-list" "$INSTALLED/etc/own-list"' \
      'rm "$INSTALLED/etc/own-list"; mv otra/own-list "$INSTALLED/etc"; rmdir otra' 'es un enlace' \
    'print 1 > uno; ln -s "$SYSTEM/uno" "$INSTALLED/etc/wait-days"' 'rm uno "$INSTALLED/etc/wait-days"' 'es un enlace' \
    'ln -s nada "$INSTALLED/etc/wait-days"' 'rm "$INSTALLED/etc/wait-days"' 'es un enlace' \
    'print 1 > "$INSTALLED/etc/wait-days"; chmod o+w "$INSTALLED/etc/wait-days"' 'rm "$INSTALLED/etc/wait-days"' \
      "chmod go-w '$INSTALLED/etc/wait-days'" \
    'mkdir "$INSTALLED/etc/wait-days"' 'rmdir "$INSTALLED/etc/wait-days"' 'wait-days no es un archivo normal' \
    'mv "$LAUNCH/$ID.bar.plist" x; mkdir "$LAUNCH/$ID.bar.plist"' 'rmdir "$LAUNCH/$ID.bar.plist"; mv x "$LAUNCH/$ID.bar.plist"' \
      'es una carpeta'
  do
    (cd "$SYSTEM" && eval "$change")
    refuses "$said"
    (cd "$SYSTEM" && eval "$undo")
  done
  install_root
  exits 0
  # Sin una lista propia que mirar, y sin nada instalado.
  rm "$INSTALLED/etc/own-list"
  chmod o+w "$INSTALLED/etc"  # podría aparecer un enlace después de mirar
  refuses "chmod go-w '$INSTALLED/etc'"
  chmod o-w "$INSTALLED/etc"
  chmod g+w "$INSTALLED"
  refuses "chmod go-w '$INSTALLED'"
  chmod g-w "$INSTALLED"
  mv "$INSTALLED" "$T"
  ln -s "$T/MacCodeGuard" "$INSTALLED"
  refuses 'es un enlace'
  rm "$INSTALLED"
  chmod g+w "$SUPPORT"
  refuses "chmod go-w '$SUPPORT'"
}

# Si la Mac se apaga después del cambio de lugar, no puede quedar un archivo vacío: antes, todo llega al disco.
test_everything_reaches_the_disk_before_the_change() {
  mac
  stage
  broken_script noted.zsh 'import ctypes, fcntl, os, sys' 'import ctypes, fcntl, os, sys
sync, change = os.fsync, os.rename
def note(text):
    with open("'"$T"'/synced", "a") as file: file.write(text + "\n")
def noted(part):
    note(os.path.realpath(fcntl.fcntl(part, fcntl.F_GETPATH, bytes(1024)).rstrip(b"\0").decode()))
    sync(part)
def changed(*names):
    note("cambio")
    change(*names)
os.fsync, os.rename = noted, changed'
  SCRIPT=$T/noted.zsh install_root
  exits 0
  local name
  local -a wanted=("$LAUNCH/$ID."{bar,launcher,update}.plist.new)
  for name in ${(f)"$(cd "$INSTALLED" && /usr/bin/find . -type f ! -name own-list.lock)"}; do wanted+=("$INSTALLED.new/${name#./}"); done
  (( $#wanted > 40 ))
  for name in "${wanted[@]}"; do
    sed '/^cambio$/q' "$T/synced" | grep -qxF -- "$name" || { print -r -- "No llegó al disco: $name"; return 1; }
  done
}

test_a_domain_added_during_the_install_is_not_lost() {
  local add
  installed
  # Lo mismo que hace own-list.zsh, con la Mac simulada.
  add="source '$INSTALLED/lib/indicators.zsh'; C2_DOMAINS=\$C2_DOMAINS STARTUP_FILES=\$STARTUP_FILES $REAL_PYTHON -I -B \
    '$REPO/src/lib/own_list.py' '$INSTALLED/etc/own-list' '$HOSTS' add domain otro.com > '$T/added' 2>&1; echo \$? >> '$T/added'"
  print -r -- "$add" > "$T/add.zsh"
  broken_script during.zsh '  only_root "$NEXT" ||' '  /bin/zsh -f "$HOME/../add.zsh" & /bin/sleep 1
  only_root "$NEXT" ||'
  SCRIPT=$T/during.zsh install_root
  exits 0
  same "$(tail -1 "$T/added")" 0
  same "$(<"$INSTALLED/etc/own-list")" 'domain mi-sitio.com
domain otro.com
file .config/alias.zsh'
  grep -qxF '0.0.0.0 otro.com' "$HOSTS"
  rm "$INSTALLED/etc/own-list"  # y con el primero de todos
  SCRIPT=$T/during.zsh install_root
  exits 0
  same "$(<"$INSTALLED/etc/own-list")" 'domain otro.com'
}

# Quien elige mientras se instala tampoco pierde lo que eligió, ni la primera vez.
test_a_wait_chosen_during_the_install_is_not_lost() {
  installed
  broken_script during.zsh '  only_root "$NEXT" ||' '  /bin/zsh -f "$HOME/../choose.zsh" & /bin/sleep 1
  only_root "$NEXT" ||'
  local days
  for days in 30 3; do
    print -r -- "$REAL_PYTHON -I -B '$REPO/src/lib/wait_days.py' '$INSTALLED/etc/wait-days' set $days > '$T/chosen' 2>&1
      echo \$? >> '$T/chosen'" > "$T/choose.zsh"
    SCRIPT=$T/during.zsh install_root
    exits 0
    same "$(<"$T/chosen")" 0
    same "$(<"$INSTALLED/etc/wait-days")" $days
  done
}

test_waits_for_a_change_of_the_list() {
  installed
  local lock=$INSTALLED/etc/own-list.lock before=$(snapshot "$SYSTEM")
  "$REAL_PYTHON" -I -B -c 'import fcntl, sys, time
with open(sys.argv[1], "ab") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    open(sys.argv[2], "w").close()
    time.sleep(60)' "$lock" "$T/taken" &
  local holder=$!
  while [[ ! -e $T/taken ]]; do sleep 0.05; done
  broken_script soon.zsh 'own-list.lock" 10' 'own-list.lock" 1'
  SCRIPT=$T/soon.zsh install_root
  kill $holder
  exits 1
  says 'está cambiando tu lista de dominios y archivos o los días de espera'
  unchanged "$before"
}

test_creates_the_folder_of_the_agents() {
  mac
  stage
  rm -r "$LAUNCH"
  install_root
  exits 0
  same "$(cd "$LAUNCH" && print -r -- *(DN))" "$ID.bar.plist $ID.launcher.plist $ID.update.plist"
  same "$(/usr/bin/stat -f %Sp "$LAUNCH")" drwxr-xr-x
}

test_an_agent_that_is_a_link_is_replaced() {
  installed
  print mío > "$T/ajeno"
  ln -sf "$T/ajeno" "$LAUNCH/$ID.bar.plist"
  install_root
  exits 0
  same "$(<"$T/ajeno")" mío
  cmp "$REPO/launchd/bar.plist" "$LAUNCH/$ID.bar.plist"
}

test_wrong_use() {
  local before
  installed
  before=$(snapshot "$SYSTEM")
  for args in '' 'stage' "$STAGE $STAGE"; do
    as_root "$STAGE/install/install-root.zsh" ${=args}
    exits 2
    says 'Uso: sudo -k'
  done
  CODE=0
  OUT=$(env -i /bin/zsh -f "$STAGE/install/install-root.zsh" "$STAGE" 2>&1) || CODE=$?
  exits 1
  says 'es del administrador'
  ln -s "$STAGE" "$T/enlace"
  install_root "$T/enlace"
  exits 1
  # Como root, con MACGUARD_TEST_ROOT: no se puede ser root aquí, así que se cambia la pregunta.
  sed 's/(( EUID == 0 ))/true/' "$STAGE/install/install-root.zsh" > "$T/root.zsh"
  not cmp -s "$T/root.zsh" "$STAGE/install/install-root.zsh"
  SCRIPT=$T/root.zsh install_root
  exits 1
  says 'solo para las pruebas'
  unchanged "$before"
}

test_setup_user_runs_from_the_installed_place() {
  installed
  CODE=0
  OUT=$(cd "$T" && env -i HOME="$T/home" PATH="$T/bin:/usr/bin:/bin" SHELL=/bin/zsh MACGUARD_TEST_ROOT="$T" \
    /bin/zsh -f "$INSTALLED/install/setup-user.zsh" 2>&1) || CODE=$?
  exits 0
  says '  Terminal: listo.'
  [[ $OUT != *'no such file or directory'* ]]
}

test_hosts_that_cannot_be_written() {
  mac
  stage
  rm "$HOSTS"
  mkdir "$HOSTS"
  install_root
  exits 3
  says 'Quedó instalada' 'No se pudo escribir el bloqueo' LAUNCHER=replaced
  only_ours_is_there
}

test_one_at_a_time() {
  installed
  local before=$(snapshot "$SYSTEM") lock=$INSTALLED.lock
  zsh -f -c 'zmodload zsh/system zsh/zselect; : > "$1"; zsystem flock "$1"; print > "$2"; zselect -t 6000' - "$lock" "$T/taken" &
  local holder=$!
  while [[ ! -e $T/taken ]]; do sleep 0.05; done
  install_root
  exits 1
  says 'está en marcha'
  uninstall_root
  exits 1
  says 'está en marcha' 'No se quitó nada'
  kill -KILL $holder
  rm "$lock"
  unchanged "$before"
  : > "$lock"  # olvidado por una que se cortó
  install_root
  exits 0
  [[ ! -e $lock ]]
}
