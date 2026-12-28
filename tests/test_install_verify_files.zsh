# Pruebas de install/verify.zsh: lo que hay en el disco. launchd es simulado.

source "$REPO/tests/install.zsh"

test_verify_says_what_is_wrong_with_the_files() {
  working
  local zshrc=$T/home/.zshrc
  cp "$HOSTS" "$T/hosts"
  each_is_wrong \
    'chmod g+w "$SUPPORT"' 'chmod g-w "$SUPPORT"' "sudo -k /bin/chmod go-w '$SUPPORT'" \
    'chmod o+w "$SYSTEM/Library"' 'chmod o-w "$SYSTEM/Library"' "sudo -k /bin/chmod go-w '$SYSTEM/Library'" \
    'chmod g+w "$LAUNCH"' 'chmod g-w "$LAUNCH"' "sudo -k /bin/chmod go-w '$LAUNCH'" \
    'chmod +a "everyone allow add_file" "$SYSTEM/etc"' 'chmod -N "$SYSTEM/etc"' "sudo -k /bin/chmod -N '$SYSTEM/etc'" \
    'chmod g+w "$INSTALLED/lib"' 'chmod g-w "$INSTALLED/lib"' 'otro programa podría cambiar «'"$INSTALLED/lib"'»' \
    'chmod o+w "$LAUNCH/$ID.bar.plist"' 'chmod o-w "$LAUNCH/$ID.bar.plist"' 'otro programa podría cambiar' \
    'chmod +a "everyone allow write" "$INSTALLED/VERSION"' 'chmod -N "$INSTALLED/VERSION"' 'otro programa podría cambiar' \
    'print 0.0.1 > "$INSTALLED/VERSION"' 'cp "$REPO/VERSION" "$INSTALLED"' 'la versión instalada no es la del clon' \
    'print x >> "$INSTALLED/lib/checks.zsh"' 'cp "$REPO/src/lib/checks.zsh" "$INSTALLED/lib"' 'no es igual en el clon y en lo instalado: lib' \
    'mkdir "$INSTALLED/lib/__pycache__"; : > "$INSTALLED/lib/__pycache__/store.cpython-39.pyc"' 'rm -r "$INSTALLED/lib/__pycache__"' \
      'Python compilado, en «'"$INSTALLED/lib/__pycache__"'»' \
    ': > "$INSTALLED/install/state.pyc"' 'rm "$INSTALLED/install/state.pyc"' \
      'y mac-code-guard nunca lo instala: '"$AUTHOR"' Cuando lo sepas, vuelve a instalar desde el clon, empezando por build.zsh.' \
    'mkdir "$INSTALLED/__PYCACHE__"' 'rmdir "$INSTALLED/__PYCACHE__"' 'Python compilado' \
    'mv "$INSTALLED/etc/python" "$T"' 'mv "$T/python" "$INSTALLED/etc"' 'el Python que anotó la instalación' \
    'cp -p "$INSTALLED/etc/python" "$T"; print /no/existe > "$INSTALLED/etc/python"; touch -r "$T/python" "$INSTALLED/etc/python"' \
      'mv "$T/python" "$INSTALLED/etc"' 'el Python que anotó la instalación' \
    'print x > "$INSTALLED/install/otro"' 'rm "$INSTALLED/install/otro"' 'lo instalado: install' \
    'print x > "$INSTALLED/otro"' 'rm "$INSTALLED/otro"' 'lo instalado: otro' \
    'rm "$INSTALLED/shell.zsh"' 'cp "$REPO/src/shell.zsh" "$INSTALLED"' 'lo instalado: shell.zsh' \
    'print >> "$INSTALLED/wait-days.zsh"' 'cp "$REPO/src/wait-days.zsh" "$INSTALLED"' 'lo instalado: wait-days.zsh' \
    'rm "$INSTALLED/lib/wait_days.py"' 'cp "$REPO/src/lib/wait_days.py" "$INSTALLED/lib"' 'lo instalado: lib' \
    'print >> "$LAUNCH/$ID.bar.plist"' 'cp "$REPO/launchd/bar.plist" "$LAUNCH/$ID.bar.plist"' 'lo instalado: '$ID.bar.plist \
    'mv "$LAUNCH/$ID.bar.plist" "$T"' 'mv "$T/$ID.bar.plist" "$LAUNCH"' 'no se pudieron mirar' \
    'mv "$zshrc" "$T/z"' 'mv "$T/z" "$zshrc"' 'La Terminal ya no revisa' \
    'chmod 0 "$zshrc"' 'chmod 644 "$zshrc"' 'No se pudo leer ~/.zshrc: macOS no lo permite' \
    'sed -i "" "/^::/d" "$HOSTS"' 'cp "$T/hosts" "$HOSTS"' 'La Mac no bloquea todos los dominios' \
    'sed -i "" "/mi-sitio/d" "$HOSTS"' 'cp "$T/hosts" "$HOSTS"' 'falta bloquear: mi-sitio.com' \
    'print hola > "$INSTALLED/etc/own-list"' 'print -l "domain mi-sitio.com" > "$INSTALLED/etc/own-list"' 'tu lista de dominios'
}

# El commit con que se compiló puede estar o no, y no se compara con el del clon.
test_verify_with_and_without_the_commit() {
  working
  local mark
  [[ ! -e $INSTALLED/COMMIT ]]  # así se comprobó en las demás pruebas
  for mark in '' -dirty; do
    print -r -- "$A_COMMIT$mark" > "$INSTALLED/COMMIT"
    verify
    exits 0
    lacks Mal: COMMIT
  done
}

# Lo que Python compiló en el clon no se instala ni se compara.
test_verify_ignores_compiled_python_of_the_clone() {
  working
  CLONE=$T/clon
  clone "$CLONE"
  mkdir "$CLONE/"{src,install}/__pycache__
  : > "$CLONE/src/__pycache__/x.pyc"
  touch "$CLONE/"{src/lib,src,install}/x.pyc
  verify
  exits 0
  lacks Mal:
}
