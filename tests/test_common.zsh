# Pruebas de src/lib/common.zsh: qué Python se usa. Con MACGUARD_TEST_ROOT no lee el que anotó la instalación, así que aquí
# corre sin ella una copia que busca lo instalado en $T.

source "$REPO/tests/build.zsh"

APPLE=/Library/Developer/CommandLineTools/usr/bin/python3

# copied: un clon con esa copia, y una carpeta instalada en $INSTALLED.
copied() {
  make_home
  INSTALLED="$T/instalada"
  mkdir -p "$INSTALLED/etc" "$T/clon/src"
  cp -R "$REPO/install" "$T/clon"
  cp -R "$REPO/src/lib" "$T/clon/src"
  sed "s|^ROOT_DIR=.*|ROOT_DIR='$INSTALLED'|" "$REPO/src/lib/common.zsh" > "$T/clon/src/lib/common.zsh"
  not cmp -s "$REPO/src/lib/common.zsh" "$T/clon/src/lib/common.zsh"
}

# uses PYTHON: ese es el que queda al cargar common.zsh, y al cargar lo que comparten los programas de la instalación.
uses() {
  local file
  for file in src/lib/common.zsh install/shared.zsh; do
    same "$(cd "$T" && env -i HOME="$T/home" PYTHON="$T/de-otro" /bin/zsh -f -c 'source "$1" && print -r -- "$PYTHON"' - "$T/clon/$file" 2>&1)" "$1"
  done
}

test_python_is_the_one_of_the_installation() {
  copied
  uses $APPLE  # todavía no hay nada instalado
  ln -s /usr/bin/true "$T/python 3.9"
  print -r -- "$T/python 3.9" > "$INSTALLED/etc/python"
  uses "$T/python 3.9"
}

# Una actualización de las Command Line Tools se lleva el que estaba anotado. Con otro de la misma carpeta de Apple se puede
# seguir vigilando, y también reparar y desinstalar.
test_python_that_cannot_be_run_is_not_used() {
  copied
  : > "$T/sin-permiso"
  ln -s /usr/bin/true "$T/python3"  # una ruta que no está completa depende de la carpeta donde se corre
  local saved
  for saved in '' /no/existe "$T" "$T/sin-permiso" python3 $'/usr/bin/true\n/usr/bin/true'; do
    print -r -- "$saved" > "$INSTALLED/etc/python"
    uses $APPLE
  done
  chmod 0 "$INSTALLED/etc/python"
  uses $APPLE
}
