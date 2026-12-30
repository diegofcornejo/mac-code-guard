#!/bin/zsh -f
# Pone las protecciones de npm, pnpm, bun, yarn y la Terminal en los archivos de la persona, y escribe config.json:
#
#   zsh install/setup-user.zsh [--clone RUTA]
#
#   --clone   la copia del repositorio con la que se instaló: ahí se buscan versiones nuevas
#
# Sin esa opción, config.json queda como está. Se corre como la persona, desde su Terminal: con su PATH se
# encuentran sus programas. Correrlo otra vez no cambia nada que ya esté bien.
#
# La espera de npm, pnpm, bun y yarn es la que eligió la persona, o 7 días si no eligió.
#
# Pone las cinco protecciones siempre, aunque falte el programa o alguna falle, y al final dice cómo quedó cada
# una. Sale con 0 si todas quedaron, 1 si alguna no y 2 si una opción está mal escrita.

REPO=${0:A:h:h}
CODE=$REPO
[[ -d $CODE/src ]] && CODE=$CODE/src  # en el repositorio está en src/; instalado, arriba
PYTHON=/Library/Developer/CommandLineTools/usr/bin/python3
WAIT_DAYS="${MACGUARD_TEST_ROOT:+$MACGUARD_TEST_ROOT/root}/Library/Application Support/MacCodeGuard/etc/wait-days"
VERSION_SECONDS=5  # cuánto se espera a que un programa diga su versión
typeset -A FILES=(npm '~/.npmrc' pnpm '~/Library/Preferences/pnpm/config.yaml' bun '~/.bunfig.toml' yarn '~/.yarnrc.yml'
  zshrc '~/.zshrc')

stop() {
  print -ru2 -- "$2"
  exit $1
}

# user_config ARGUMENTO…: sin las variables de la Terminal, que podrían cambiar lo que hace Python.
user_config() { /usr/bin/env -i HOME="$HOME" "$PYTHON" -I -B "$REPO/install/user_config.py" "$@"; }

# version PROGRAMA: su versión, o nada si no contesta bien y pronto. El programa corre fuera de cualquier proyecto,
# porque el package.json de uno puede hacer que se descargue otra versión, y sin permiso para usar la red.
version() {
  local text
  [[ -n ${commands[$1]-} ]] || return
  text=$(COREPACK_ENABLE_NETWORK=0 "$PYTHON" -I -B - "${commands[$1]}" $VERSION_SECONDS <<'PY'
import os, select, signal, subprocess, sys, time
deadline = time.monotonic() + float(sys.argv[2])
program = subprocess.Popen([sys.argv[1], "--version"], cwd="/", start_new_session=True,
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
said = b""
while len(said) < 200 and select.select([program.stdout], [], [], max(0, deadline - time.monotonic()))[0]:
    piece = os.read(program.stdout.fileno(), 200)
    if not piece:
        break
    said += piece
try:
    os.killpg(program.pid, signal.SIGKILL)  # un hijo suyo podría seguir
except OSError:
    pass  # ya terminó
sys.stdout.write(said.decode("ascii", "replace"))
PY
  ) 2>/dev/null
  text=${text%%$'\n'*}
  [[ $text == <0-9999>.<0-9999>.[0-9A-Za-z.+-]## ]] && print -r -- "$text"
}

# reads_another PARTE: imprime la variable de la Terminal que hace que ese programa lea otro archivo. Falla si ninguna.
reads_another() {
  local -a others
  local name other folder=
  case $1 in
    npm) others=(NPM_CONFIG_USERCONFIG '' npm_config_userconfig '') ;;
    pnpm) others=(PNPM_CONFIG_HOME /config.yaml XDG_CONFIG_HOME /pnpm/config.yaml) ;;
    bun) others=(XDG_CONFIG_HOME /.bunfig.toml) ;;
    yarn) others=(YARN_RC_FILENAME '' yarn_rc_filename '') folder=$HOME/ ;;  # solo cambia el nombre
    zshrc) others=(ZDOTDIR /.zshrc) ;;
  esac
  for name other in "${others[@]}"; do
    [[ -n ${(P)name-} ]] || continue
    other=$folder${(P)name}$other
    if [[ ${other:A} != ${${FILES[$1]/#\~/$HOME}:A} ]]; then
      print -r -- $name
      return
    fi
  done
  return 1
}

# state PARTE: en una línea, cómo quedó. Usa lo que dejaron las otras funciones en FAILED y VERSIONS.
state() {
  local part=$1 name=${1/#zshrc/Terminal} variable shell=${${SHELL-}:t} old
  if [[ -n ${FAILED[$part]-} ]]; then
    print -r -- "$name: falta algo. Arriba dice qué hacer con ${FILES[$part]}."
  elif variable=$(reads_another $part); then
    print -r -- "$name: puesto, pero no protege: $variable hace que ${part/#zshrc/zsh} lea otro archivo." \
      "Copia ahí lo que tiene ${FILES[$part]} de mac-code-guard. Si ya está ahí, sigue."
  elif [[ $part == zshrc && $shell != zsh ]]; then
    print -r -- "$name: puesto, pero tu Terminal usa ${${shell//[^a-zA-Z0-9._-]/?}:-otro programa}: npm-guard y la orden" \
      'mac-code-guard solo cargan en zsh. Las protecciones de npm, pnpm, bun y yarn 4.10 o más nuevo sí funcionan.'
  elif [[ $part == zshrc ]]; then
    print -r -- "$name: listo. Abre una Terminal nueva para que empiece."
  elif [[ $part == yarn ]]; then  # no se le pregunta su versión: con cualquier orden, yarn corre código del proyecto
    print -r -- "$name: listo para la 4.10 o una más nueva, y para yarn 1 desde una Terminal con npm-guard." \
      'Las demás no esperan.'
  elif [[ -n ${VERSIONS[$part]-} ]]; then
    if old=$(_npm_guard_outdated $part ${VERSIONS[$part]}); then
      print -r -- "$name: puesto, pero todavía no protege. $old"
    else
      print -r -- "$name: listo."
    fi
  elif [[ -n ${commands[$part]-} ]] || [[ $part == npm && -d ${NVM_DIR:-$HOME/.nvm}/versions/node ]]; then
    print -r -- "$name: puesto. No se pudo ver la versión de $part: tiene que ser la ${_npm_guard_minimum[$part]} o una más nueva."
  else
    print -r -- "$name: listo para cuando lo instales."
  fi
}

setopt extended_glob
(( EUID == 0 )) && stop 1 'Corre esto sin sudo, con tu usuario: cambia los archivos de tu carpeta.'
[[ ${HOME-} == /* && -d $HOME ]] || stop 2 'No se sabe cuál es tu carpeta: falta HOME.'
[[ -x $PYTHON ]] || stop 1 'Faltan las herramientas de Apple. Instálalas con: xcode-select --install'
source "$CODE/npm-guard/npm-guard.zsh" || exit  # sabe qué versiones sirven

config=()
while (( $# )); do
  case $1 in
    --clone)
      [[ ${2-} == /* && ( -f $2/.git || -f $2/.git/HEAD ) ]] ||
        stop 2 '--clone necesita la ruta completa de una copia del repositorio.' ;;
    *) stop 2 'Uso: zsh install/setup-user.zsh [--clone RUTA]' ;;
  esac
  config+=("$1" "$2")
  shift 2
done

typeset -A FAILED VERSIONS
result=0
(( ! $#config )) || user_config config --home "$HOME" "${config[@]}" || result=1
days=$("$PYTHON" -I -B "$CODE/lib/wait_days.py" "$WAIT_DAYS" show 2>/dev/null) || {
  print -r -- "No se pudieron leer los días de espera que elegiste${days:+: $days}. Se usan 7. Elígelos otra vez en «Ajustes»."
  days=7
}
for part in npm pnpm bun; do VERSIONS[$part]=$(version $part); done
for part in npm pnpm bun yarn zshrc; do
  extra=()
  [[ $part != npm || -z $VERSIONS[npm] ]] || extra=(--npm-version $VERSIONS[npm])
  user_config apply --home "$HOME" --part $part --days $days $extra || FAILED[$part]=1
done

print -r -- $'\nCómo quedó:'
for part in npm pnpm bun yarn zshrc; do
  print -r -- "  $(state $part)"
  [[ -z ${FAILED[$part]-} ]] && ! reads_another $part > /dev/null || result=1
done
exit $result
