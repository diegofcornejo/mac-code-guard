#!/bin/zsh -f
# Compila mac-code-guard. No instala nada ni escribe en el repositorio:
#
#   zsh install/build.zsh                      deja en ~/Library/Caches/mac-code-guard-build/stage lo que
#                                              después copia el paso de administrador
#   zsh install/build.zsh --test-script RUTA   deja al lado, en test, una lanzadora de prueba que corre RUTA
#   zsh install/build.zsh --test-root RUTA     deja al lado, en test, una app del ícono que usa la Mac simulada de RUTA
#
# Al lado de VERSION deja COMMIT: el commit del clon, con «-dirty» al final si tenía cambios. Si no se sabe, no hay archivo.
#
# Trabaja en una carpeta nueva y la cambia de lugar al final: si algo falla, lo anterior queda como estaba.
# Sale con 1 si no se pudo compilar y con 2 si la opción está mal escrita.

PATH=/usr/bin:/bin:/usr/sbin:/sbin
umask 022
setopt pipe_fail
export LC_ALL=C  # el orden de los archivos no depende del idioma

REPO=${0:A:h:h}
BUILD=$HOME/Library/Caches/mac-code-guard-build
ROOT_DIR='/Library/Application Support/MacCodeGuard'
TOOLS=/Library/Developer/CommandLineTools  # es de root. Xcode no: vive en /Applications
MIN_MACOS=14.0  # solo se escribe aquí
GIT_LIMIT=30  # segundos para saber el commit

fail() {
  print -ru2 -- "No se terminó: $1"
  exit 1
}

# clean ORDEN…: sin las variables de la Terminal, que pueden cambiar el compilador, el SDK o las opciones.
# Tampoco TMPDIR: si su ruta tiene una tilde, el compilador de Swift se cae. Sin ella usa la carpeta del sistema.
clean() { /usr/bin/env -i PATH="$PATH" HOME="$HOME" DEVELOPER_DIR="$TOOLS" "$@"; }

# source_hash CARPETA: cambia con cualquier archivo de la app, también su ícono, o con la versión mínima de macOS, y con
# nada más.
source_hash() {
  local sums
  sums=$(cd "$1" && clean /usr/bin/shasum -a 256 -- *) || return
  print -r -- "macOS $MIN_MACOS"$'\n'"$sums" | clean /usr/bin/shasum -a 256 | /usr/bin/cut -d ' ' -f 1
}

# use_test_path ARCHIVO COMIENZO RUTA: en la línea «COMIENZO"RUTA"» de ARCHIVO, pone la ruta de prueba.
# Si el cambio no se hiciera, la app de prueba correría la vigilancia de verdad o usaría sus datos.
use_test_path() {
  local code=$(<"$1") line=$'\n'"$2\"$3\""$'\n'
  local changed=${code/"$line"/$'\n'$2\"$TEST_PATH\"$'\n'}
  [[ $changed != "$code" && ( -z $3 || $changed != *"$3"* ) ]] ||
    fail "no se pudo poner la ruta de prueba en app/${1:h:t}/${1:t}."
  print -r -- "$changed" > "$1"
}

# build_app CARPETA NOMBRE: compila y firma app/CARPETA como NOMBRE.app, y deja al lado NOMBRE.srchash.
# El instalador conserva la app que ya está si ese texto es igual, porque una nueva pierde su permiso.
build_app() {
  local name=$2 source=$WORK/$1 id rule=
  local -a constraint
  local contents=$NEW/$name.app/Contents
  print -r -- "Compilando $name.app…"
  # Se compila una copia, para que el .srchash sea de lo mismo que se compiló.
  /bin/mkdir -p "$source" "$contents/"{MacOS,Resources} &&
    /bin/cp "$REPO/app/$1/"*.(swift|plist) "$REPO/app/AppIcon.icns" "$source" &&
    /bin/cp "$source/AppIcon.icns" "$contents/Resources" || fail "no se pudo copiar app/$1 o app/AppIcon.icns."
  id=$(/usr/bin/plutil -extract CFBundleIdentifier raw -o - "$source/Info.plist") ||
    fail "app/$1/Info.plist no tiene identificador."
  if [[ -n $TEST_PATH ]]; then
    case $1 in
      launcher) use_test_path "$source/main.swift" 'let script = ' "$ROOT_DIR/mac-code-guard.zsh" ;;
      bar) use_test_path "$source/Commands.swift" 'let testRoot = ' '' ;;
    esac
    id+=.test
  else
    source_hash "$source" > "$NEW/$name.srchash" || fail "no se pudo calcular $name.srchash."
    if [[ $1 == launcher ]]; then
      # La de prueba no la lleva, porque las pruebas la inician directamente.
      constraint=(--launch-constraint-parent "$source/parent.plist")
      rule=' con la regla de que solo launchd la inicie, y sin ella no se instala. Puede que este macOS no la conozca'
    fi
  fi
  /usr/bin/plutil -replace CFBundleIdentifier -string $id -o "$contents/Info.plist" "$source/Info.plist" &&
    /usr/bin/plutil -replace LSMinimumSystemVersion -string $MIN_MACOS "$contents/Info.plist" ||
    fail "no se pudo preparar Info.plist de $name.app."
  # Los módulos del SDK se arman cada vez, aunque tarde unos segundos más: otro programa pudo cambiar los guardados.
  clean "$TOOLS/usr/bin/swiftc" -O -sdk "$TOOLS/SDKs/MacOSX.sdk" -target $ARCH-apple-macos$MIN_MACOS \
    -module-name $name -module-cache-path "$WORK/modules" -o "$contents/MacOS/$name" "$source"/*.swift &&
    [[ -x $contents/MacOS/$name ]] || fail "$name.app no compila."  # codesign firma una app aunque no tenga programa
  clean /usr/bin/codesign -s - -o runtime -i $id $constraint "$NEW/$name.app" || fail "no se pudo firmar $name.app$rule."
}

# clone_commit: el commit del clon. Termina en «-dirty» si git ve un cambio en lo que sigue, o si hay un archivo nuevo en lo que
# se copia. Si algo no se pudo saber, no imprime nada y falla.
# Va aparte, en una subshell, porque common.zsh y git.zsh usan los mismos nombres para otras cosas.
clone_commit() (
  setopt extended_glob
  folder=$WORK
  (( EUID )) || exit 1  # git corre lo que diga la configuración de la persona: nunca como root
  unset EPOCHREALTIME  # si la Terminal trae una así, zsh no pone su reloj
  zmodload zsh/zselect && zmodload -F zsh/datetime p:EPOCHREALTIME &&
    source "$REPO/src/lib/common.zsh" 2>/dev/null && source "$REPO/src/lib/git.zsh" 2>/dev/null || exit 1
  trap stop EXIT
  trap 'exit 129' HUP
  trap 'exit 130' INT
  trap 'exit 143' TERM
  CLONE=$REPO WORK=$folder DEADLINE=$(( EPOCHREALTIME + GIT_LIMIT ))
  open_clone && ask rev-parse --verify HEAD && [[ $REPLY == [0-9a-f](#c40) ]] || exit 1
  commit=$REPLY
  shows_changes && ask status --porcelain --untracked-files=no && changes=$REPLY && installed_changes || exit 1
  print -r -- "$commit${${changes:-$REPLY}:+-dirty}"
)

TEST_PATH=
target=$BUILD/stage
if (( $# )); then
  TEST_PATH=${2-}
  target=$BUILD/test
  # Va dentro de una cadena de Swift: con una comilla, una barra invertida o un salto de línea sería código.
  if [[ $# != 2 || $1 != --test-(script|root) || $2 != /* || $2 == *[\"\\$'\n\r']* ]]; then
    print -ru2 -- 'Uso: zsh install/build.zsh [--test-script RUTA | --test-root RUTA]. La ruta es completa y sin' \
      'comillas dobles, \ ni saltos de línea.'
    exit 2
  fi
fi

[[ -x $TOOLS/usr/bin/swiftc && -d $TOOLS/SDKs/MacOSX.sdk ]] ||
  fail 'faltan las Command Line Tools de Apple. Instálalas con «xcode-select --install» y vuelve a correr esto.'

ARCH=x86_64
[[ $(/usr/sbin/sysctl -n hw.optional.arm64 2>/dev/null) != 1 ]] || ARCH=arm64  # uname miente con Rosetta

/bin/mkdir -p "$BUILD" && WORK=$(/usr/bin/mktemp -d "$BUILD/new.XXXXXX") || fail "no se pudo escribir en $BUILD."
trap '/bin/rm -rf "$WORK"' EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
NEW=$WORK/result
/bin/mkdir "$NEW" || fail "no se pudo escribir en $WORK."

commit=
[[ -n $TEST_PATH ]] || commit=$(clone_commit)

[[ ${1-} == --test-root ]] || build_app launcher MacCodeGuard
[[ ${1-} == --test-script ]] || build_app bar MacCodeGuardBar

if [[ -z $TEST_PATH ]]; then
  /bin/cp -R "$REPO/"{src,launchd,install,VERSION} "$NEW" || fail 'no se pudo copiar el código.'
  # git no muestra estos archivos, y Python podría correr el compilado en vez del código: install-root.zsh no lo acepta.
  /usr/bin/find "$NEW" '(' -iname __pycache__ -o -iname '*.pyc' -o -name .DS_Store ')' -prune -exec /bin/rm -rf '{}' + ||
    fail 'no se pudo limpiar la copia del código.'
  # Se pregunta otra vez: si el clon cambió mientras tanto, lo que se compiló y lo que se copió no son del mismo commit.
  if [[ -n $commit && $(clone_commit) == "$commit" ]]; then
    print -r -- "$commit" > "$NEW/COMMIT" || /bin/rm -f "$NEW/COMMIT"
  fi
fi

trap '' HUP INT TERM  # el cambio no se interrumpe
if [[ -e $target || -L $target ]]; then
  /bin/mv "$target" "$WORK/previous" || fail "no se pudo reemplazar $target."
fi
/bin/mv "$NEW" "$target" || fail "no se pudo escribir $target."
print -r -- "Listo: el resultado está en $target"
