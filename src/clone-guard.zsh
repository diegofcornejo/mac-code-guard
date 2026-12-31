# clone-guard: antes de un git clone o un gh repo clone, si la opción está activa, dice de quién es el dueño y
# pregunta qué hacer. Con la opción apagada, git y gh funcionan como si no existiera. Lo carga shell.zsh desde
# ~/.zshrc. Las decisiones las toma repos/clone_guard.py; aquí solo se pregunta y se corre git.

typeset -g _clone_guard_folder=${${(%):-%x}:A:h}
typeset -g _clone_guard_helper=$_clone_guard_folder/repos/clone_guard.py

function _clone_guard_python {
  emulate -L zsh
  local py=
  if [[ -r $_clone_guard_folder/etc/python ]]; then
    py=$(<$_clone_guard_folder/etc/python)
  fi
  [[ -n $py && -x $py ]] || py=/Library/Developer/CommandLineTools/usr/bin/python3
  print -r -- "$py"
}

function _clone_guard_define {
  emulate -L zsh
  setopt no_aliases
  local file=${(qq)_clone_guard_folder}/clone-guard.zsh
  local load="if [[ -z \"\${_clone_guard_folder-}\" ]] || (( ! \${+functions[_clone_guard_run]} )); then [[ ! -r $file ]] || source $file; fi;"
  functions[$1]="$load if (( \${+functions[_clone_guard_run]} )); then _clone_guard_run $1 \"\$@\"; else command $1 \"\$@\"; fi"
}

function _clone_guard_give_back {
  emulate -L zsh
  (( ${+functions[__clone_guard_their_$1]} )) || return 1
  functions -c "__clone_guard_their_$1" "$1"
  unfunction "__clone_guard_their_$1"
}

function _clone_guard_call {
  if _clone_guard_give_back "$1"; then
    { "$@" } always { _clone_guard_settle }
  else
    command "$@"
  fi
}

function _clone_guard_settle {
  emulate -L zsh
  setopt no_aliases
  local name
  for name in git gh; do
    [[ ${functions[$name]-} != *_clone_guard_run* ]] || continue
    if (( ! ${+functions[$name]} )); then
      (( ! ${+functions[__clone_guard_their_$name]} )) || unfunction __clone_guard_their_$name
    elif [[ ${functions[$name]} != *_clone_guard_* ]]; then
      functions -c $name __clone_guard_their_$name
    fi
    _clone_guard_define $name
  done
  for name in ${${(k)functions[(I)__clone_guard_their_*]}#__clone_guard_their_}; do
    [[ ${functions[$name]-} == *_clone_guard_run* ]] || unfunction __clone_guard_their_$name
  done
}

# _clone_guard_read VARIABLE: lee una línea de la Terminal con 60 segundos de espera. Falla si no contestó.
function _clone_guard_read {
  emulate -L zsh
  local said
  if ! read -r -t 60 said; then
    print -ru2 -- ""
    return 1
  fi
  print -r -- "$said"
}

function _clone_guard_prompt {
  local start='' end=''
  if [[ -t 2 && ! -v NO_COLOR ]]; then
    start=$'\033[36;1m'
    end=$'\033[0m'
  fi
  print -ru2 -n -- "${start}${1}${end} "
}

function _clone_guard_analyze {
  local py=$(_clone_guard_python) helper=$_clone_guard_helper
  local url=$1 directory=$2
  local pref declared
  local engine
  engine=$("$py" -I -B "${_clone_guard_folder}/repos/sandbox_info.py" name 2>/dev/null)
  [[ -z $engine ]] || print -ru2 -- "Sandbox · $engine"
  print -ru2 -- 'La instalación puede ejecutar código en una máquina desechable.'
  print -ru2 -- 'Los servidores externos pueden ver tu IP.'
  print -ru2 -- 'Las consultas a OSV incluyen nombres y versiones de paquetes.'
  print -ru2 -- 'Los registros de dominios reciben el dominio principal.'
  print -ru2 -- 'La herramienta no envía credenciales en esas consultas.'
  print -ru2 -- ''
  pref=$("$py" -I -B "$helper" get-install 2>/dev/null)
  local hint='[S/n]' default=s
  if [[ $pref == n ]]; then hint='[s/N]'; default=n; fi
  _clone_guard_prompt "¿Instalar las dependencias en el sandbox? $hint"
  local said said2 install=0 review=0
  said=$(_clone_guard_read) || return 1
  said=${said//[[:space:]]/}
  if [[ -z $said ]]; then
    [[ $default == s ]] && install=1
  elif [[ ${said:l} == (s|si|sí|y|yes) ]]; then
    install=1
  fi
  if (( install )); then
    "$py" -I -B "$helper" set-install s >/dev/null 2>&1
  else
    "$py" -I -B "$helper" set-install n >/dev/null 2>&1
  fi
  print -ru2 -- ''
  print -ru2 -- 'Buscar dominios descarga y lee todos los paquetes, incluidos los indirectos.'
  print -ru2 -- 'Tarda varios minutos más y no ejecuta nada.'
  print -ru2 -- 'OSV y las fechas de publicación se consultan siempre.'
  print -ru2 -- ''
  _clone_guard_prompt '¿Buscar dominios en el código de los paquetes? [s/N]'
  if said2=$(_clone_guard_read); then
    said2=${said2//[[:space:]]/}
    [[ ${said2:l} == (s|si|sí|y|yes) ]] && review=1
  fi
  local -a args=(--analyze-repo "$url")
  (( install )) && args+=(--install)
  (( review )) && args+=(--review-package-code)
  if (( ! ${+functions[mac-code-guard]} )); then
    print -ru2 -- "mac-code-guard: no está la orden para analizar. No se clonó nada."
    return 1
  fi
  MACGUARD_QUIET_ENGINE=${engine:+1} mac-code-guard "${args[@]}"
  local code=$?
  if (( code == 130 || code == 3 )); then
    print -ru2 -- "mac-code-guard: no se clonó nada."
    return 1
  fi
  local report
  if ! report=$("$py" -I -B "$helper" last-report 2>/dev/null); then
    print -ru2 -- "mac-code-guard: no se encontró el informe del análisis. No se clonó nada."
    return 1
  fi
  local -a fields=("${(f)report}")
  local conclusion=${fields[1]-} address=${fields[2]-} branch=${fields[3]-} commit=${fields[4]-}
  local can_clone=0 word
  if [[ $conclusion == no ]]; then
    _clone_guard_prompt 'Recomendación: no lo clones. Para continuar, escribe «clonar»:'
    word=$(_clone_guard_read) || return 1
    [[ ${word:l} == clonar ]] && can_clone=1
  else
    _clone_guard_prompt '¿Clonar el repositorio? [s/N]'
    word=$(_clone_guard_read) || return 1
    word=${word//[[:space:]]/}
    [[ ${word:l} == (s|si|sí|y|yes) ]] && can_clone=1
  fi
  if (( ! can_clone )); then
    print -ru2 -- "mac-code-guard: no se clonó nada."
    return 1
  fi
  local parent=${PWD:A} target=
  if [[ -n $directory ]]; then
    local resolved
    if [[ $directory == /* ]]; then resolved=$directory; else resolved=${PWD:A}/$directory; fi
    resolved=${resolved%/}
    parent=${resolved:h}
    target=${resolved:t}
  fi
  local -a clone_args=(do-clone "$address" "$branch" "$commit" "$parent")
  [[ -n $target ]] && clone_args+=("$target")
  "$py" -I -B "$helper" "${clone_args[@]}"
}

function _clone_guard_run {
  local prog=$1
  shift
  if [[ ${MAC_CODE_GUARD_CLONE-} == once ]]; then
    _clone_guard_call "$prog" "$@"
    return $?
  fi
  if [[ ! -r $_clone_guard_helper ]]; then
    print -ru2 -- "clone-guard: falta clone_guard.py, así que la orden continúa, sin preguntar."
    _clone_guard_call "$prog" "$@"
    return $?
  fi
  local py=$(_clone_guard_python) out=
  out=$("$py" -I -B "$_clone_guard_helper" decide "$prog" "$@" 2>/dev/null) || out=off
  local -a fields=("${(f)out}")
  local action=${fields[1]-off}
  case $action in
    prompt) ;;
    *) _clone_guard_call "$prog" "$@"; return $? ;;
  esac
  local url=${fields[2]-} server=${fields[3]-} owner=${fields[4]-} directory=${fields[6]-}
  if [[ ! -t 0 ]]; then
    print -ru2 -- "mac-code-guard: antes de clonar «$owner», de $server, hay que preguntar, y aquí no hay una Terminal. Pídele a la persona que diga si confía, o sigue con una de estas dos órdenes:"
    print -ru2 -- "  mac-code-guard --analyze-repo ${(q)url}"
    print -ru2 -- "  MAC_CODE_GUARD_CLONE=once ${(q)prog} ${(@q)@}"
    return 1
  fi
  print -ru2 -- "mac-code-guard · «$owner» aún no está en tu lista de confianza en $server."
  print -ru2 -- ''
  _clone_guard_prompt '  1) Analizar en el sandbox antes de clonar'
  print -ru2 -- ' ← Enter'
  print -ru2 -- "  2) Clonar esta vez sin analizar"
  print -ru2 -- "  3) Confiar siempre en «$owner» en $server y clonar"
  print -ru2 -- "  4) Cancelar"
  _clone_guard_prompt 'Elige una opción [1]:'
  local answer
  answer=$(_clone_guard_read) || return 1
  answer=${answer//[[:space:]]/}
  case ${answer:-1} in
    1) _clone_guard_analyze "$url" "$directory"; return $? ;;
    2) _clone_guard_call "$prog" "$@"; return $? ;;
    3)
      if ! "$py" -I -B "$_clone_guard_helper" trust "$server" "$owner" >/dev/null 2>&1; then
        print -ru2 -- "mac-code-guard: no se pudo guardar el dueño. No se clonó nada."
        return 1
      fi
      print -ru2 -- "mac-code-guard: se guardó «$server/$owner» entre los dueños en los que confías."
      _clone_guard_call "$prog" "$@"; return $? ;;
    *)
      print -ru2 -- "mac-code-guard: no se clonó nada."
      return 1 ;;
  esac
}

_clone_guard_settle
