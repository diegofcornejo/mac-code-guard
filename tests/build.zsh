# Ayudas para las pruebas que compilan: test_launcher.zsh y test_bar.zsh.

APPLE_TOOLS=/Library/Developer/CommandLineTools/usr/bin

# alone ORDEN…: el compilador de Apple usa hasta 1.5 GB, así que tests/all.zsh da un archivo para que nunca haya dos a
# la vez. Se llama en una subshell: el turno termina con ella.
alone() {
  if [[ -n ${MACGUARD_COMPILE_TURN-} ]]; then
    zmodload zsh/system
    zsystem flock "$MACGUARD_COMPILE_TURN" || return
  fi
  "$@"
}

# clone CARPETA: lo que usa build.zsh, en un clon aparte.
clone() {
  mkdir -p "$1"
  cp -R "$REPO/"{app,install,launchd,src,VERSION,.gitignore} "$1"
}

# repo CARPETA ARGUMENTO…: git sin la configuración de quien corre las pruebas, y sin su mantenimiento automático: después de
# un commit reempaqueta por detrás, y un clon hecho en ese momento falla.
repo() {
  /usr/bin/env -i PATH=/usr/bin:/bin HOME="$T/home" GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 \
    git -C "$1" -c user.name=x -c user.email=x@x -c maintenance.auto=false -c gc.auto=0 "${@[2,-1]}"
}

# only_app CLON CARPETA MÓDULOS: ese clon compila solo app/CARPETA, y guarda en MÓDULOS los del SDK, que se arman en
# 12 s cada vez. Lo demás de build.zsh queda igual.
only_app() {
  local line=" build_app $2 " cache='cache-path "$WORK/modules"' script=$1/install/build.zsh
  grep -qF -- "$line" "$script" && grep -qF -- "$cache" "$script" &&
    sed -i '' -e "/$line/b" -e '/ build_app /d' -e "s|$cache|cache-path '$3'|" "$script"
}

# Un compilador que no compila: deja un programa vacío donde le piden y anota sus opciones, qué variables recibió y
# el código.
FAKE_COMPILER='echo "$@" >> "$0.args"
env | cut -d = -f 1 > "$0.env"
for file; do case $file in *.swift) cat "$file" ;; esac; done > "$0.source"
while [ "$1" != -o ]; do shift; done
echo "#!/bin/sh" > "$2"
chmod +x "$2"'

# fast_clone CARPETA [CÓDIGO]: un clon con ese compilador, o con uno que corre CÓDIGO en sh.
fast_clone() {
  clone "$1"
  mkdir -p "$1.tools/usr/bin" "$1.tools/SDKs/MacOSX.sdk"
  print -r -- $'#!/bin/sh\n'"${2-$FAKE_COMPILER}" > "$1.tools/usr/bin/swiftc"
  chmod +x "$1.tools/usr/bin/swiftc"
  sed -i '' "s|^TOOLS=.*|TOOLS='$1.tools'|" "$1/install/build.zsh"
  grep -qF "$1.tools" "$1/install/build.zsh"
}

# build CLON OPCIÓN…: compila ese clon. El resultado queda en `built CLON`, y el código de salida en CLON.code.
build() {
  local code=0
  HOME="$1.home" zsh -f "$1/install/build.zsh" "${@[2,-1]}" > "$1.out" 2> "$1.err" || code=$?
  print $code > "$1.code"
}
built() { print -r -- "$1.home/Library/Caches/mac-code-guard-build"; }

# built_with CLON CÓDIGO: el código con el que salió.
built_with() {
  [[ $(<"$1.code") == $2 ]] && return
  print -r -- "${1:t} salió con $(<"$1.code") y no con $2:"
  cat "$1.out" "$1.err"
  return 1
}

# contains BINARIO TEXTO
contains() { LC_ALL=C grep -qaF -- "$2" "$1"; }

# minimum BINARIO: la versión mínima de macOS que tiene escrita.
minimum() { $APPLE_TOOLS/otool -l "$1" | awk '$1 == "minos" { print $2 }'; }

# plist_is ARCHIVO JSON: tiene exactamente eso.
plist_is() {
  "$PYTHON" -I -B -c '
import json, plistlib, sys
with open(sys.argv[1], "rb") as file: found = plistlib.load(file)
if found != json.loads(sys.argv[2]): sys.exit(f"{sys.argv[1]} tiene {found}")' "$1" "$2"
}

# has_the_icon APP: el del repositorio, dentro de una firma que vale y con la regla de siempre: es esa compilación y ninguna
# otra. Con esa regla, macOS recuerda el permiso mientras la app no cambie.
has_the_icon() {
  cmp "$REPO/app/AppIcon.icns" "$1/Contents/Resources/AppIcon.icns"
  same "$(plutil -extract CFBundleIconFile raw "$1/Contents/Info.plist")" AppIcon
  # Los mismos que acepta install-root.zsh.
  same "$(cd "$1" && find . -type f | LC_ALL=C sort)" "./Contents/Info.plist
./Contents/MacOS/${1:t:r}
./Contents/Resources/AppIcon.icns
./Contents/_CodeSignature/CodeResources"
  codesign --verify --strict "$1"
  contains "$1/Contents/_CodeSignature/CodeResources" Resources/AppIcon.icns
  [[ $(codesign -d -r- "$1" 2>/dev/null) =~ '^(# )?designated => cdhash H"[0-9a-f]{40}"$' ]]
}

# same LO_QUE_HAY LO_ESPERADO
same() {
  [[ $1 == "$2" ]] && return
  print -r -- "Hay: $1"
  print -r -- "Se esperaba: $2"
  return 1
}
