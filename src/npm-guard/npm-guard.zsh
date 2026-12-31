# npm-guard: antes de que npm, npx, pnpm, pnpx (o pn y pnx), bun, bunx o yarn descarguen un paquete que tú nombraste, también
# con corepack, lo revisa npm-guard.py (malware conocido, antigüedad, descargas, scripts de instalación, nombres parecidos a
# los de paquetes populares…). También revisa el proyecto que se va a instalar: qué código corre, qué protecciones cambia y si
# trae malware conocido. Lo carga shell.zsh desde ~/.zshrc. Cómo se usa: `mcg npm-guard ayuda`.
#
# Las dependencias de un paquete que nombras no pasan por aquí: las cubren ~/.npmrc (versiones con más días que los que
# elegiste, scripts solo de paquetes permitidos), la configuración global de pnpm, ~/.bunfig.toml y ~/.yarnrc.yml. yarn 1 no
# tiene una espera propia: corre detrás de un filtro, que le esconde las versiones muy nuevas. Tampoco puede correr los scripts
# de unos paquetes y no los de otros: se le pide que no corra ninguno, y los corre yarn_scripts.py.
#
# Todo esto corre dentro de la Terminal de la persona, con sus opciones, sus alias y sus funciones. No deja nada
# más que las funciones y nombres que empiezan con _npm_guard_ o __npm_guard_, y al cargarse no imprime ni inicia nada.

# Los alias y estas opciones cambian cómo se lee un archivo: se apagan hasta el final de este.
typeset -ga _npm_guard_options  # así no avisa nada con warn_create_global, si esto se carga desde una función
typeset -g _npm_guard_name _npm_guard_folder
_npm_guard_options=()
for _npm_guard_name in 'aliases' 'sh_glob' 'ignore_braces' 'ignore_close_braces' 'csh_junkie_quotes'; do
  if [[ -o "$_npm_guard_name" ]]; then _npm_guard_options+=("$_npm_guard_name"); fi
done
'builtin' 'unsetopt' 'aliases' 'sh_glob' 'ignore_braces' 'ignore_close_braces' 'csh_junkie_quotes'

_npm_guard_folder=${${(%):-%x}:A:h}

# --- Las funciones npm, npx, pnpm, pnpx, pn, pnx, bun, bunx, yarn, yarnpkg y corepack ---

# _npm_guard_define NOMBRE FUNCIÓN SI_FALTA: define NOMBRE, que corre FUNCIÓN con su nombre y sus argumentos.
# Un agente de programación empieza con una copia de las funciones de la persona, sin variables y sin las que
# empiezan con un solo _. Por eso la ruta de este archivo va escrita adentro: si falta algo, lo carga otra vez, y si
# el archivo ya no está, corre SI_FALTA.
function _npm_guard_define {
  emulate -L zsh
  setopt no_aliases
  local file=${(qq)_npm_guard_folder}/npm-guard.zsh
  functions[$1]="if [[ -z \"\${_npm_guard_folder-}\" ]] || (( ! \${+functions[$2]} )); then
  [[ ! -r $file ]] || source $file
fi
if (( \${+functions[$2]} )); then
  $2 $1 \"\$@\"
else
  $3
fi"
}

# _npm_guard_main PROGRAMA ARGUMENTO…: revisa, y corre el programa si no se canceló.
# Esta función, _npm_guard_behind, _npm_guard_steps, _npm_guard_launch y _npm_guard_call no empiezan con `emulate`: una función
# de la persona tiene que correr con las opciones de la persona. Por eso solo usan lo que significa lo mismo con cualquier
# opción.
function _npm_guard_main {
  if _npm_guard_disabled; then
    _npm_guard_call "$@"
    return $?
  fi
  local _npm_guard_code=0 _npm_guard_seen= _npm_guard_step=before _npm_guard_run=_npm_guard_steps
  typeset +x _npm_guard_seen  # con all_export le llegaría a yarn, y a lo que corre con él. `local +x` no alcanza
  local _npm_guard_who=$1  # con corepack, _npm_guard_check pone ahí el gestor que corre
  local -a _npm_guard_words _npm_guard_filter _npm_guard_set _npm_guard_scripts
  _npm_guard_check "$@" || _npm_guard_code=$?
  case $_npm_guard_code in  # al final de la orden, para que ganen
    0) ;;
    10) set -- "$@" --ignore-scripts ;;
    11) set -- "$@" --ignore-pnpmfile ;;
    12) set -- "$@" --ignore-scripts --ignore-pnpmfile ;;
    3[3-9]|[45][0-9]|6[0-3])  # de yarn: lo que dice yarn_plan.py
      _npm_guard_change "$_npm_guard_code" "$@"
      set -- "${_npm_guard_words[@]}" ;;
    96|100) _npm_guard_run=_npm_guard_behind ;;
    *) return 1 ;;
  esac
  "$_npm_guard_run" "$@" && return 0  # con ||, Ctrl-C saldría con otro código
  _npm_guard_explain "$_npm_guard_who" "$?" "$_npm_guard_code"
}

# _npm_guard_steps PROGRAMA ARGUMENTO…: corre la orden, con lo que va antes y después de ella. Lo que falla detiene lo que
# sigue, y la orden sale con su código. Mirar qué cambió va justo después de yarn: si un script cambia después un archivo que se
# selló, no fue yarn, y la próxima vez se pregunta.
function _npm_guard_steps {
  _npm_guard_launch _npm_guard_scripts before && _npm_guard_go order && _npm_guard_launch "$@" && _npm_guard_go after && {
    [[ -z $_npm_guard_seen ]] || _npm_guard_come_back || :
    _npm_guard_launch _npm_guard_scripts after && return 0
  }
  _npm_guard_say_stopped "$?"
}

# _npm_guard_go before|order|after: anota en qué paso va, para saber después cuál falló.
function _npm_guard_go {
  emulate -L zsh
  _npm_guard_step=$1
}

# _npm_guard_launch PROGRAMA ARGUMENTO…: corre el programa con las variables que necesita, que terminan con la orden.
function _npm_guard_launch {
  local _npm_guard_one
  case $_npm_guard_code in 3[3-9]|[45][0-9]|6[0-3]|96|100)
    if (( _npm_guard_code & 2 )); then local -x YARN_NPM_MINIMAL_AGE_GATE=0; fi
    if (( ( _npm_guard_code & 12 ) == 4 )); then local -x YARN_IGNORE_SCRIPTS=true; fi ;;
  esac
  for _npm_guard_one in "${_npm_guard_set[@]}"; do local -x "$_npm_guard_one"; done  # las del filtro
  # Sin esto, npm saca de su caché el paquete que tenga la huella que dice la lista, aunque sea otro. Le gana al .npmrc del
  # proyecto, y termina con la orden: como opción, después de un -- sería un paquete.
  if [[ ${NPM_GUARD-} != off ]]; then
    case $_npm_guard_who in npm|corepack) local -x npm_config_prefer_online=true ;; esac
    case $1 in  # el proyecto elegiría de dónde saca corepack el gestor. Los demás pueden ser los suyos
      corepack|np[mx]|pn*|yarn*)
        _npm_guard_say_ignored "$1"
        local -x COREPACK_ENV_FILE=0 ;;
    esac
  fi
  case $1 in
    _npm_guard_scripts) "$@" ;;
    *) _npm_guard_call "$@" ;;
  esac
}

# _npm_guard_scripts before|after|stopped: corre los scripts que yarn 1 no corre, con las opciones de yarn_scripts.py que la
# revisión dejó en la lista que se llama igual. Si no dejó ninguna, no hace nada, y sin un `preinstall`, tampoco antes de yarn.
# Usan la Terminal, como si los corriera yarn.
function _npm_guard_scripts {
  emulate -L zsh
  local -a order
  (( $#_npm_guard_scripts )) && [[ $1 != before || -n ${(M)_npm_guard_scripts:#--preinstall} ]] || return 0
  if ! _npm_guard_ready yarn_scripts.py $1 "${_npm_guard_scripts[@]}"; then
    print -ru2 -- 'npm-guard: no se encontró Python o npm-guard.py, así que no corrió ningún script de instalación.'
    return 1
  fi
  COREPACK_ENV_FILE=0 "${order[@]}"
}

# _npm_guard_say_stopped CÓDIGO: cuando sigue algo que Ctrl-Z detuvo, zsh no dice cómo terminó. Lo que falta no corre, y se
# dice. Y cuando falla `yarn create`: yarn 1 le pasa la variable de los scripts al programa que corre, y un yarn del 2.0 al
# 4.14 se detiene con ella. Sale con CÓDIGO.
function _npm_guard_say_stopped {
  emulate -L zsh
  (( $#_npm_guard_scripts )) || return $1
  if [[ $_npm_guard_step == order && -n ${(M)_npm_guard_scripts:#create} && $1 != (129|130|131|143|145|146|149|150) ]]; then
    print -ru2 -- "npm-guard: «yarn create» terminó con un error. Corrió sin scripts de instalación, y un yarn más nuevo "\
"que el 1 se puede detener por eso. Si el proyecto nuevo usa otro yarn, repite la orden con NPM_GUARD=off delante."
  fi
  [[ $1 == (145|146|149|150) ]] || return $1
  case $_npm_guard_step in
    before)
      print -ru2 -- "npm-guard: el script «preinstall» se detuvo, y no se sabe cómo terminó, así que yarn no corrió. "\
"Repite la orden." ;;
    order) _npm_guard_scripts stopped ;;
  esac
  return $1
}

# _npm_guard_behind PROGRAMA ARGUMENTO…: corre esa orden de yarn 1 detrás del filtro, y si falla, dice si la espera tuvo que
# ver. Si el filtro no abre, no la corre.
# Con Ctrl-Z, zsh sigue en una copia y lo de `always` corre también aquí: la copia tiene sus propias puntas, y el filtro sigue
# abierto hasta que ella termina.
function _npm_guard_behind {
  local _npm_guard_pid= _npm_guard_hold= _npm_guard_notes=
  typeset +x _npm_guard_pid _npm_guard_hold _npm_guard_notes
  {
    _npm_guard_open "$@" || return 1
    _npm_guard_steps "${_npm_guard_words[@]}" && return 0
    _npm_guard_say_why "$?"
  } always {
    _npm_guard_close
  }
}

# _npm_guard_come_back: después de una orden de yarn que terminó bien. Si solo cambió archivos suyos, el proyecto sigue siendo
# de confianza. No dice nada, tarda unos segundos como mucho, y la orden de la persona sale con su código aunque pulse Ctrl-C o
# Ctrl-\. Ctrl-Z tampoco hace nada, salvo en los primeros milisegundos: mira _npm_guard_start. Un `trap '' QUIT` fuera de
# $( … ) haría que después Ctrl-\ cierre la Terminal.
function _npm_guard_come_back {
  emulate -L zsh
  trap '' INT
  : "$(trap '' INT QUIT; _npm_guard_start yarn_after.py "$_npm_guard_seen" &>/dev/null)"
}

# _npm_guard_change CÓDIGO PROGRAMA ARGUMENTO…: deja esa orden de yarn en _npm_guard_words, sin --no-time-gate o con la opción
# que no corre ningún script.
function _npm_guard_change {
  emulate -L zsh
  local -i code=$1 place
  shift
  while (( code & 1 )); do
    place=${@[(ie)--no-time-gate]}
    (( place <= $# && place < ${@[(ie)--]} )) || break
    argv[place]=()
  done
  case $(( code & 12 )) in
    8) set -- "$@" --mode=skip-build ;;
    12) set -- "$@" --skip-builds ;;  # la de yarn 2
  esac
  _npm_guard_words=("$@")
}

# _npm_guard_say_ignored PROGRAMA: si ese programa es de corepack y en esta carpeta, o en una de más arriba, hay un archivo que
# le cambiaría las variables, dice que no lo va a leer.
function _npm_guard_say_ignored {
  emulate -L zsh
  local name=${COREPACK_ENV_FILE:-.corepack.env} place=${PWD:A} file
  [[ $name != 0 ]] || return 0
  while file=${${name:#/*}:+${place%/}/}$name; [[ ! -e $file && ! -L $file ]]; do
    [[ $place != / ]] || return 0
    place=${place:h}
  done
  if [[ $1 != corepack ]] && (( ! ${+functions[__npm_guard_their_$1]} )); then
    [[ ${$(whence -p -- $1):A} == */corepack/dist/* ]] || return 0
  fi
  file=${file:h:A}/${file:t}
  [[ $file != ${HOME:A}/* ]] || file=\~${file#${HOME:A}}
  print -ru2 -- "npm-guard: «${(V)file}» puede cambiar qué gestor corre corepack y de dónde lo baja. Esta orden no lo lee."
}

# _npm_guard_call PROGRAMA ARGUMENTO…: lo corre sin revisar nada. Si la persona ya tenía una función con ese nombre,
# corre esa, con su nombre: el plugin de nvm de oh-my-zsh, por ejemplo, se borra, carga nvm y corre "$0".
# La de la persona queda como __npm_guard_their_PROGRAMA, con dos _ para que llegue a la Terminal de un agente.
function _npm_guard_call {
  if _npm_guard_give_back "$1"; then
    { "$@" } always { _npm_guard_settle }
  else
    command "$@"
  fi
}

function _npm_guard_give_back {
  emulate -L zsh
  (( ${+functions[__npm_guard_their_$1]} )) || return 1
  functions -c "__npm_guard_their_$1" "$1"
  unfunction "__npm_guard_their_$1"
}

# Pone nuestras funciones donde no estén, y guarda las que encuentre en su lugar.
function _npm_guard_settle {
  emulate -L zsh
  setopt no_aliases
  local name
  for name in npm npx pnpm pnpx pn pnx bun bunx yarn yarnpkg corepack; do
    [[ ${functions[$name]-} != *_npm_guard_main* ]] || continue
    if (( ! ${+functions[$name]} )); then
      (( ! ${+functions[__npm_guard_their_$name]} )) || unfunction __npm_guard_their_$name  # se borró: ya no hace falta
    elif [[ ${functions[$name]} != *_npm_guard_* ]]; then  # si no, es la de otro npm-guard, y sobra
      functions -c $name __npm_guard_their_$name
    fi
    _npm_guard_define $name _npm_guard_main \
      "print -ru2 -- 'npm-guard: falta npm-guard.zsh, así que la orden continúa, sin revisar los paquetes.'; command $name \"\$@\""
  done
  for name in ${${(k)functions[(I)__npm_guard_their_*]}#__npm_guard_their_}; do
    [[ ${functions[$name]-} == *_npm_guard_* ]] || unfunction __npm_guard_their_$name
  done
}

# Si npm era una función de la persona, lo más probable es que cargue nvm la primera vez. Entonces `node` o `nvm`
# hacen lo mismo y borran todas, también las nuestras: hay que volver a ponerlas después de la primera llamada.
function _npm_guard_wrap_siblings {
  emulate -L zsh
  setopt no_aliases
  local name body
  local -aU siblings
  for name in ${(k)functions[(I)__npm_guard_their_*]}; do
    body=${functions[$name]}
    siblings+=(nvm node ${(k)functions[(Re)$body]})
  done
  for name in ${siblings:#__npm_guard_*}; do
    (( ${+functions[$name]} )) && [[ ${functions[$name]} != *_npm_guard_* ]] || continue
    functions -c $name __npm_guard_their_$name
    _npm_guard_define $name _npm_guard_call "command $name \"\$@\""
  done
}

# --- Qué se revisa ---

# _npm_guard_check PROGRAMA ARGUMENTO…: revisa los paquetes que nombra esa línea, y el proyecto que instala. Falla si hay
# que cancelar, y sale con 10, 11 o 12 si hay que agregarle las opciones con las que no corre el código del proyecto. Con yarn,
# el código dice todo lo que hay que cambiarle a la orden.
function _npm_guard_check {
  emulate -L zsh
  [[ ${NPM_GUARD-} != off ]] || return 0
  local -a words=("$@") packages kind
  local odd= more= advice= by= did=instaló
  if [[ $1 == corepack ]]; then
    whence -p corepack >/dev/null || (( ${+functions[__npm_guard_their_corepack]} )) || return 0  # dirá que no está
    _npm_guard_read_corepack "${@[2,-1]}" || did=corrió
    _npm_guard_who=${words[1]-}
    (( $#words || $#odd )) || return 0
  fi
  if [[ -z $odd && $_npm_guard_who == yarn* ]]; then
    _npm_guard_ask_yarn "${words[@]}"
  else
    [[ -n $odd ]] || _npm_guard_parse "${words[@]}"
    if [[ -n $odd ]]; then
      [[ $odd != *=*[@?#%]* ]] || odd=${odd%%=*}  # puede tener una contraseña
      print -ru2 -- "npm-guard: no se entiende «${(V)odd}$more» en esta orden, así que no se $did nada. $advice"
      return 1
    fi
    # npx y npm init sin un paquete también cuentan: el .npmrc de un proyecto puede decir qué corren
    (( $#packages || ${kind[(Ie)--project]} )) || [[ $_npm_guard_who == np[mx] && ${kind[1]-} == --exec ]] || return 0
    local -A manager=(npm npm npx npx pnpm pnpm pnpx pnpm pn pnpm pnx pnpm bun bun bunx bun corepack corepack)
    local run=_npm_guard_python
    [[ $_npm_guard_who != corepack ]] || run=_npm_guard_look  # `corepack up` puede instalar con yarn
    $run ${manager[$_npm_guard_who]} $kind ${by:+--by=$by} --go-on-32 -- "${packages[@]}"
  fi
  local code=$?
  case $code in
    32) ;;
    0)  # es también lo de un programa vacío o a medias
      print -ru2 -- "npm-guard: la revisión no llegó a decir si se puede seguir, así que no se corrió nada. Vuelve a instalar "\
"mac-code-guard."
      return 1 ;;
    10)  # pnpm no acepta la misma opción dos veces
      [[ $_npm_guard_who == (pnpm|pn) ]] || return 10
      (( ! ${kind[(Ie)--ignore-pnpmfile]} )) || return 10
      (( ! ${kind[(Ie)--ignore-scripts]} )) || return 11
      return 12 ;;
    127)
      print -ru2 -- \
        'npm-guard: no se encontró Python o npm-guard.py, así que la orden continúa, sin revisar los paquetes ni el código del proyecto.' ;;
    <33-63>|96|100)
      [[ $_npm_guard_who == (yarn*|corepack) ]] || return 1
      return $code ;;
    *) return 1 ;;
  esac
}

# _npm_guard_read_corepack ARGUMENTO…: deja en `words` la orden del gestor que va a correr corepack, vacía si no instala nada, y
# en `by`, con qué versión. corepack descarga y corre cualquier programa que se le pida por su dirección: lo que no está en esta
# lista queda en `odd`, y entonces falla.
function _npm_guard_read_corepack {
  emulate -L zsh
  setopt extended_glob
  local word=${1-} name version usual=
  local -a names=(npm npx pnpm pnpx yarn yarnpkg) order extra
  words=() by=corepack
  advice='Después de corepack va el gestor, como en corepack yarn add x, o una de sus órdenes, como en corepack enable.'
  (( $# )) || return 0
  shift
  case $word in
    cache|disable|enable|hydrate|install|pack|prepare) return 0 ;;
    -h|--help|-v|--version) (( $# )) || return 0 ;;
    up|use)
      [[ "$*" != (-h|--help) && ( $# -gt 0 || $word == up ) ]] || return 0
      if [[ $word == up ]]; then
        extra=("$@") words=(corepack) kind=(--project --as-is) by=
      else
        extra=(${(M)@:#-*} "${@[2,-1]}") names=(npm pnpm yarn) word=$1 usual=\*
        order=(install --)  # con -- la revisión sabe que no se le puede agregar nada
      fi
      if (( $#extra )); then
        odd=$extra[1] advice='Quítala, y repite la orden.'
      elif (( $#words )); then
        return 0
      fi ;;
  esac
  name=${word%%@*}
  version=${${${word#$name}#@}:-$usual}
  if [[ -z $odd ]] && (( ${names[(Ie)$name]} )); then
    if [[ $version == [-0-9A-Za-z._+^~\<\>=\|\ \*]# ]]; then
      (( $#order )) || order=("$@")
      words=($name "${order[@]}")
      by+=${version:+@$version}
      return 0
    fi
    advice='Escribe una versión, como en yarn@4.12.0.'
  fi
  odd=${odd:-${word:-\'\'}}
  if [[ $odd == (#b)([^@:=?#%]#[@:=?#%])?* ]]; then odd=$match[1] more=…; fi  # lo que sigue puede tener una contraseña
  return 1
}

# _npm_guard_ask_yarn PROGRAMA ARGUMENTO…: qué instala una orden de yarn depende de cuál corre, y eso lo sabe Python. Aquí solo
# se separan las que no instalan nada, como `yarn dev`: con ellas Python corre solo si algo puede elegir otro yarn, porque tarda
# en empezar. Sale con 32 si sigue, con 127 si no se pudo revisar, con lo que hay que cambiarle a la orden, o con 0 si la
# revisión no llegó a decirlo. Con corepack, `by` dice en qué versión.
function _npm_guard_ask_yarn {
  emulate -L zsh
  setopt extended_glob
  local program=$1 look=
  local -a words=("${@[2,-1]}")
  shift
  if [[ -z $by ]]; then
    whence -p -- "$program" >/dev/null || (( ${+functions[__npm_guard_their_$program]} )) || return 32  # dirá que no está
  fi
  # Las opciones que en todos los yarn van solas
  while [[ ${words[1]-} == (-s|--silent|--verbose|--offline|--prefer-offline|--json|--non-interactive|--no-progress) ]]; do
    shift words
  done
  [[ $by != *@[^0-9]#2(|[^0-9]*) ]] || look=own  # la 2 se detiene por una línea de la protección, y eso se explica
  (( ! ${words[(Ie)dedupe]} )) || look=own  # en `yarn -s highest dedupe`, esa palabra es el valor de -s
  while [[ ${words[1]-} == workspace ]] && (( $#words > 2 )); do  # en esa carpeta puede correr otro yarn
    look=own
    shift 2 words
  done
  case "${words[1]-} ${words[2]-}" in
    (|install|add|remove|up|upgrade|upgrade-interactive|upgradeInteractive|import|dedupe|rebuild|unplug|create|dlx)\ *)
      look=all ;;
    (-v|--version|-h|--help|workspaces\ (list|info))(|\ )) ;;
    # Aquí depende del yarn, o de lo que sigue
    (-*|*[/\\]*|workspace|workspaces|check|global|init|link|pack|plugin|search|set|unlink|version)\ *) look=own ;;
  esac
  if [[ $look != all ]]; then
    if [[ -z $look ]]; then
      _npm_guard_other_yarn
      (( $? != 1 )) || return 32  # con otro código no se sabe: zsh da 146 si se detuvo con Ctrl-Z, aunque después siga
    fi
    _npm_guard_start yarn_own.py ${by:-yarn} "$@" 2>/dev/null
    case $? in
      32) return 32 ;;
      4) return 48 ;;
      5) return 36 ;;
    esac
  fi
  _npm_guard_look yarn --words ${by:+--by=$by} -- "$@"
  local code=$?
  [[ $code == (0|<32-63>|96|100|127) ]] || code=1
  return $code
}

# _npm_guard_other_yarn: si una variable, o algo de esta carpeta o de una de más arriba, puede hacer que corra otro yarn. Todo
# va en una subshell, para no dejar cargados los módulos.
function _npm_guard_other_yarn {
  emulate -L zsh
  setopt extended_glob
  [[ -z ${(k)parameters[(I)(#i)yarn_(yarn_path|plugins)]} ]] || return 0  # para yarn 2 o más nuevo, con cualquier mayúscula
  (
    zmodload zsh/system
    zmodload -F zsh/stat b:zstat
    LC_ALL=C
    local place=${PWD:A} home=${HOME:A} name file text chunk
    local -a names=(.yarnrc .yarnrc.yml) programs mode
    local -i fd limit=262144
    for name in ${(k)parameters[(I)(#i)yarn_rc_filename]}; do names+=(${(P)name}); done
    for name in ${${by:+corepack}:-yarn} node; do  # yarn empieza con «#!/usr/bin/env node»
      for file in "${path[@]}"; do
        file=${${file:-.}:a}/$name
        [[ -f $file && -x $file ]] || continue
        programs+=($file ${file:h:A}/$name ${file:A})
        break
      done
    done
    while true; do
      if [[ $home/ != ${place%/}/* ]]; then  # lo de la carpeta personal, y lo de más arriba, es de la persona
        (( ! ${programs[(I)${(b)place}/*]} )) || exit 0
      fi
      if [[ ! $place -ef $home ]]; then
        for name in $names; do [[ ! -e ${place%/}/$name && ! -L ${place%/}/$name ]] || exit 0; done
      fi
      # El package.json puede pedir un yarn por su dirección. Si no se puede leer o pasa del límite, lo mira Python
      file=${place%/}/package.json text=
      if [[ -e $file || -L $file ]]; then
        sysopen -r -o nonblock,cloexec -u fd -- $file 2>/dev/null || exit 0
        zstat -s -A mode -f $fd +mode
        [[ $mode == -* ]] || exit 0
        while true; do
          sysread -i $fd -s $limit chunk || { (( $? == 5 )) || exit 0; break }  # 5 es que se acabó
          text+=$chunk
          (( $#text < limit )) || exit 0
        done
        exec {fd}<&-
        # Lo que queda sin las versiones exactas. La 2 se detiene por una línea de la protección, y eso se explica
        text=${text//\"packageManager\"[[:space:]]#:[[:space:]]#\"([a-z]##~yarn)@[0-9a-zA-Z.+\/=-]#\"}
        text=${text//\"packageManager\"[[:space:]]#:[[:space:]]#\"yarn@(<0-1>|<3->).[0-9a-zA-Z.+\/=-]#\"}
        [[ $text != *(packageManager|\\u)* ]] || exit 0
      fi
      [[ $place != / ]] || exit 1
      place=${place:h}
    done
  )
}

# _npm_guard_npm_order PALABRA: deja en REPLY la orden de npm (11.19) que es esa palabra. Falla si no es ninguna. Como
# npm, acepta installTest por install-test, y el comienzo de una orden si no hay otra que empiece igual.
function _npm_guard_npm_order {
  emulate -L zsh
  setopt extended_glob
  local MATCH MBEGIN MEND  # los cambia (#m)
  local word=${1//(#m)[A-Z]/-${(L)MATCH}}
  local -a found names=(
    access adduser approve-scripts audit bugs cache ci completion config dedupe deny-scripts deprecate diff dist-tag
    docs doctor edit exec explain explore find-dupes fund get help help-search init install install-ci-test
    install-scripts install-test link ll login logout ls org outdated owner pack ping pkg prefix profile prune publish
    query rebuild repo restart root run sbom search set shrinkwrap stage star stars start stop team test token trust
    undeprecate uninstall unpublish unstar update version view whoami
    author home issues info show find add unlink remove rm r un rb list ln create i it cit u up c s se tst t ddp v
    run-script clean-install clean-install-test x why la verison ic innit in ins inst insta instal isnt isnta isntal
    isntall install-clean isntall-clean hlep dist-tags upgrade udpate rum sit urn ogr add-user
  )
  if (( ! ${names[(Ie)$word]} )); then
    found=(${(M)names:#${(b)word}*})
    (( $#found == 1 )) || return 1
    word=$found
  fi
  REPLY=$word
}

# Deja en `packages` los paquetes que se van a descargar, y en `kind` las opciones para npm-guard.py: con --project, la
# orden instala también lo que dice el proyecto. Lo que se escribe en la orden les gana a los archivos: lo que cambia una
# protección se pasa como --nombre=valor. En `odd` queda la opción por la que la orden no se entiende, y en `advice`, cómo
# escribirla.
function _npm_guard_parse {
  emulate -L zsh
  setopt extended_glob
  local program=$1 word action= first= only_words= after_option= age_option folder_option value everywhere= REPLY
  local project= as_is= scripts= hooks= alone= name ate= MATCH MBEGIN MEND
  local special='(color=always|(optional|production|workspaces|yes)=null)'  # las de sí o no que aceptan algo más
  local -i is_on nos count=0
  shift
  [[ $program != pn(|x) ]] || program=pnp${${program#pn}:-m}  # Homebrew instala pnpm y pnpx también con esos nombres
  # Las opciones que llevan su valor en la palabra siguiente, sin los guiones, y las de npm que son sí o no, con las
  # cortas aparte. Las de npm salen de su código (11.19); las otras, de --help de pnpm 12.30 y bun 1.4.
  local -a with_value yes_or_no short age written folder found orders named renamed
  case $program in
    npm|npx)
      age_option=min-release-age folder_option=prefix
      yes_or_no=(
        all allow-same-version allow-scripts-pending allow-scripts-pin audit bin-links bypass-2fa color commit-hooks
        dangerously-allow-all-scripts description dev diff-ignore-all-space diff-name-only diff-no-prefix diff-text dry-run
        engine-strict expect-results force foreground-scripts format-package-lock fund git-tag-version global global-style
        if-present ignore-scripts include-attestations include-staged include-workspace-root init-private install-links json
        legacy-bundling legacy-peer-deps link long offline omit-lockfile-registry-resolved optional package-lock
        package-lock-only packages-all parseable prefer-dedupe prefer-offline prefer-online production progress provenance
        read-only rebuild-bundle save save-bundle save-dev save-exact save-optional save-peer save-prod shrinkwrap
        sign-git-commit sign-git-tag strict-allow-scripts strict-peer-deps strict-ssl timing unicode update-notifier usage
        version versions workspaces workspaces-update yes
      )
      short=(
        a c f g h l m n p q s v w y '?' B C D E H L O P S d dd ddd ws iwr reg enjoy-by quiet silent verbose desc help local no
        porcelain readonly
      )
      with_value=(
        w c C L m enjoy-by reg _auth access allow-directory allow-file allow-git allow-remote allow-scripts also
        audit-level auth-type before browser ca cache cache-max cache-min cafile call cert cidr cpu depth diff diff-dst-prefix
        diff-src-prefix diff-unified editor expect-result-count expires fetch-retries fetch-retry-factor
        fetch-retry-maxtimeout fetch-retry-mintimeout fetch-timeout git globalconfig heading https-proxy include
        init-author-email init-author-name init-author-url init-license init-module init-type init-version
        init.author.email init.author.name init.author.url init.license init.module init.version install-strategy key
        libc local-address location lockfile-version loglevel logs-dir logs-max maxsockets message min-release-age
        min-release-age-exclude name node-gyp node-options noproxy omit only orgs orgs-permission os otp
        pack-destination packages packages-and-scopes-permission password prefix preid provenance-file proxy registry
        replace-registry-host save-prefix sbom-format sbom-type scope scopes script-shell searchexclude searchlimit
        searchopts searchstaleness shell tag tag-version-prefix token-description umask user-agent userconfig viewer
        which workspace
      )
      [[ $program == npm ]] || with_value+=(npm node-arg n) ;;
    pnpm|pnpx)
      age_option=minimum-release-age folder_option=dir
      with_value=(
        C F dir prefix filter filter-prod reporter registry loglevel store store-dir virtual-store-dir global-dir global-bin-dir
        modules-dir lockfile-dir cache-dir state-dir package-import-method network-concurrency child-concurrency
        workspace-concurrency fetch-retries fetch-timeout node-linker hoist-pattern public-hoist-pattern tag save-prefix
        save-catalog-name resolution-mode cpu os libc allow-build minimum-release-age userconfig env-file
        npmrc-auth-file workspace-packages https-proxy http-proxy no-proxy test-pattern changed-files-ignore-pattern
        user-agent merge-git-branch-lockfiles-branch-pattern fetch-warn-timeout-ms fetch-min-speed-ki-bps pnpr-server
        node-options script-shell pnpmfile global-pnpmfile minimum-release-age-exclude never-built-dependencies
      )
      # Las demás órdenes: otra palabra después de una opción que no se conoce es su valor
      orders=(
        access adduser approve-builds audit bin bugs c cache cat-file cat-index catalog change changelog clean completion
        config dedupe deploy deprecate dislink dist-tag dist-tags docs doctor edit env exec fetch find find-hash fund get help
        home ignored-builds import info init issues la licences licenses link list ll ln login logout ls outdated owner owners
        pack pack-app patch patch-commit patch-remove peers ping pipeline pkg prefix profile prune publish rb rebuild remove
        repo restart rm root rt run run-script runtime s sbom se search self-update set set-script setup show ss stage star
        stars start stop store t tasks team test token tst un undeprecate uni uninstall unlink unpublish unstar up update
        upgrade userconfig v version view whoami why with
      ) ;;
    bun|bunx)
      age_option=minimum-release-age folder_option=cwd
      with_value=(
        F c config cwd cache-dir registry backend filter linker omit network-concurrency concurrent-scripts
        minimum-release-age minimum-release-age-excludes ca cafile catalog cpu os libc env-file
      ) ;;
  esac
  [[ $program != (npx|pnpx|bunx) ]] || action=exec

  while (( $# )); do
    word=$1
    shift
    # Un guion solo es para npm y npx el nombre de un paquete, y casi siempre es una opción con un espacio de más
    [[ $word != - || -z $action || -n $only_words$first ]] || odd=- advice='Si es parte de una opción, quita el espacio, como en -g.'
    if [[ -z $only_words && $word == -* ]]; then
      if [[ $word == *=* ]]; then after_option=; else after_option=1; fi
      name=${${word%%=*}##-##} nos=0 is_on=0 ate=
      # Varias letras son varias opciones: -fC web es -f -C web, y para pnpm -Cweb es -C web
      if [[ $program == pnp[mx] && $word == -[CF]?* ]]; then
        set -- "${word[1,2]}" "${${word[3,-1]}#=}" "$@"
        continue
      elif [[ $program == pnp[mx] && $word == -[a-zA-Z][^=]* || $program == np[mx] &&
              $name == [aBcCdDEfghHlLmnOpPqsSvwy\?](#c2,) && $name != (all|ca|call|dd|ddd|ws|npm) ]]; then
        if [[ $program != npx ]]; then
          set -- "-${name[1]}" "-${${word##-##}[2,-1]}" "$@"
          continue
        elif [[ $word != -[dqsy]## || ${1-} == (true|false|null) ]]; then  # npx lee las demás de otra forma
          odd=${word%%=*} advice='Escribe cada letra por separado.'
        fi
      fi
      (( ++count ))
      # npx se salta la palabra que sigue a una opción que no conoce, y sigue buscando opciones
      if [[ $program == npx && $word != *=* && $name != (package|browser|no-install|always-spawn|ignore-existing) ]]; then
        found=($yes_or_no ${short:#(no|local)} $with_value)
        (( ${found[(Ie)$name]} )) || ate=1
      fi
      if [[ $program == pnp[mx] && $name == config.* ]]; then  # --config.ignoreScripts es --ignore-scripts
        name=${(L)${name#config.}//(#m)[A-Z]/-$MATCH}
      fi
      while [[ ${(L)name} == no-?* ]] && (( ! ${with_value[(Ie)$name]} && ! ${short[(Ie)${name[4,-1]}]} )); do
        name=${name[4,-1]}  # --no-x es --x=false
        (( ++nos ))
      done
      if (( $#short && ! ${with_value[(Ie)$name]} && ! ${yes_or_no[(Ie)$name]} && ! ${short[(Ie)$name]} )); then
        found=(${(M)with_value:#${(b)name}*} ${(M)yes_or_no:#${(b)name}*})
        found=(${found:|short})
        (( $#found == 1 )) || found=(${(M)short:#${(b)name}*})
        (( $#found != 1 )) || name=$found  # npm completa un nombre cortado
      fi
      # Solo npx, bunx y bun x leen -p como --package, y npx también --p
      [[ $word != -##p(=*|) || ( $program != (npx|bunx) && "$program $action" != 'bun exec' ) ]] || name=package
      if [[ $word == *=* ]]; then value=${word#*=}; else value=${1-}; fi
      # Para npm, --=x es el paquete x, y con --y=-- o --- se acaban las opciones
      [[ $word == (-|--) || -n $name && ( $word != *=* || ${(L)name} != no- && $value != --## ) ]] || odd=$word advice='Quítala, y repite la orden.'
      # Según la opción, npm toma lo que sigue como su valor, como otra opción o como un paquete. Solo se leen las formas
      # claras: con las demás no se instala nada.
      if [[ $name == package ]] || (( ${with_value[(Ie)$name]} )); then
        if [[ $nos == 0 && $word == *=* ]]; then
          # Aunque lleve un =, npm lee --tag=--save como dos opciones. El de node-options sí empieza por un guion
          [[ $value != -[^0-9]* || $name == node-options ]] || odd=$word advice='Quítala, y repite la orden.'
        elif (( ! nos )); then
          # npx cree que --browser va sola
          [[ $value != -* && $program$ate$name != npxbrowser && $name$# != package0 ||
             $name == node-options && $value != -- && ( $program == npm || $program == npx && $value == *=* ) ]] ||
            odd=$word advice="Escribe su valor con un =, como en ${(V)word}=valor."
        elif [[ $name == package || $value != (true|false) && ( -n $value || $word == *=* ) ]]; then
          [[ $word == *=<-> && $name == min-release-age ||
             $word != *=* && $name == (cache|proxy|https-proxy|before) && $value != (null|<->) ]] ||
            odd=${word%%=*} advice='Quítala, y repite la orden.'
        fi
      elif (( $#short && ( nos || ${yes_or_no[(Ie)$name]} || ${short[(Ie)${name#(#i)no-}]} ) )); then
        # Para npm, --save=x es --save y el paquete x, --silent=true es --loglevel=silent y el paquete «true», y en
        # --yes null a, el paquete es a
        if [[ $word != *=* ]]; then
          [[ $value != (true|false|null|always) || $value == (true|false) && $name != (d|dd|ddd|q|quiet|s|silent|verbose) ||
             $value == always && ( $name != color || $word == --color ) ]]
        else
          (( ! ${short[(Ie)${name#(#i)no-}]} )) && [[ $value == (true|false) || $name=$value == ${~special} ]]
        fi || odd=${word%%=*} advice='Va sola, sin un valor.'
      fi
      if [[ $value == (true|false) || $word != *=* ]]; then
        [[ $value == false ]]
        is_on=$(( $? ^ (nos % 2) ))
      fi
      if (( nos )) && [[ $word != *=<-> ]]; then
        if (( is_on )); then value=true; else value=false; fi
      fi
      case $name in
        ${~age_option})
          # Con otra cosa, cada gestor entiende una espera distinta: para npm un espacio es ninguna
          if [[ $value == [0-9](#c1,15) ]]; then
            age=(--min-age=$value)
          else
            odd=${word%%=*} advice='Escribe solo un número entero.'
          fi ;;
        B) written+=(--save-bundle=true) ;;
        reg|registry) written=(${written:#--registry=*} "--registry=$value") ;;
        @*:registry) written+=("--$name=$value") ;;
        tag) [[ $program == bun* || -z $value ]] || written=(${written:#--tag=*} "--tag=$value") ;;
        C|${~folder_option}) (( nos || ! $# )) && [[ $word != *=* || $nos != 0 ]] || folder=("--folder=$value") ;;
        prefix) if [[ $program == pnp[mx] && ( $word == *=* || $# != 0 ) ]]; then renamed=("--folder=$value"); fi ;;
        # Para toda la Mac no se instala el proyecto, y npm no lee su .npmrc. Si algo dice que no, cuenta eso.
        g|global) if (( ! is_on )); then everywhere=no; else everywhere=${everywhere:-yes}; fi ;;
        L|location) if [[ $value != global ]]; then everywhere=no; else everywhere=${everywhere:-yes}; fi ;;
        local) everywhere=no ;;
        h|H|'?'|help|usage) (( ! is_on )) || project=no ;;
        ignore-(scripts|pnpmfile))
          if [[ $name == ignore-pnpmfile ]]; then
            if (( is_on )); then hooks=--$name; else hooks=; fi
          elif (( is_on )); then
            scripts=--$name written=(${written:#--$name=*})
          else
            scripts= written=(${written:#--$name=*} --$name=false)
          fi
          [[ $word != --config.* ]] || as_is=--as-is ;;  # no se sabe si le ganaría la que se agregue
        ws|workspaces) if [[ $value == false ]]; then alone=--no-workspaces; else alone=; fi ;;
        # Las que cambian qué puede correr código, la espera, la lista de paquetes o la configuración que se lee
        strict-allow-scripts|dangerously-allow-all-*|never-built-dependencies|allow-scripts|allow-git|allow-remote|\
        script-shell|node-options|git|node-gyp|extension-file|pnpmfile|global-pnpmfile|before|*release-age-exclude(|s)|\
        minimum-release-age-strict|package-lock|shrinkwrap|lockfile|shared-workspace-lockfile|git-branch-lockfile|\
        lockfile-dir|userconfig|globalconfig|scope|save-bundle)
          [[ $word == *=* || $value == (true|false) ]] || (( ${with_value[(Ie)$name]} )) || value=true
          written+=("--$name=$value") ;;
        c|config) [[ $program != bun* ]] || written+=("--config=$value") ;;
      esac
      [[ $name != package ]] || word=--package${word#${word%%=*}}
      if [[ $word == -- ]]; then
        only_words=1 ate= as_is=--as-is  # lo que se agregue después ya no sería una opción
      elif [[ $word == --package=* ]]; then
        named+=("${word#*=}")
      elif [[ $word == --package ]]; then
        named+=("${@[1]}")
        shift $(( $# > 0 ))
      elif (( ! nos && ${with_value[(Ie)$name]} )) && [[ $word != *=* && $word != --config.* ]]; then
        (( $# )) || as_is=--as-is  # tomaría como su valor la opción que se agregue
        shift $(( $# > 0 ))
        after_option=
        # pnpm lee aquí una lista, sin decir dónde termina: se saltan los nombres conocidos
        while [[ $program == pnp[mx] && $word == --(cpu|os|libc) &&
                 ${1-} == (x64|ia32|arm|arm64|ppc64|riscv64|s390x|loong64|darwin|linux|win32|freebsd|glibc|musl|current) ]]; do
          shift
        done
      elif [[ $program == npm && -n ${1-} && $1 != -* ]] &&
           [[ $word != *=* && ( $1 == (true|false) || $word=$1 == --color=always ) ]]; then
        shift  # valen solas, pero también con un valor
      fi
      continue
    fi
    if [[ -z $action ]]; then
      if [[ $program != npm ]]; then
        REPLY=$word
      elif ! _npm_guard_npm_order "$word"; then
        [[ -z $after_option ]] || { after_option=; continue }  # era el valor de una opción que no está en la lista
        REPLY=
      fi
      case "$program $REPLY" in
        npm\ (install|i|in|ins|inst|insta|instal|isnt|isnta|isntal|isntall|add|install-test|it)) action=install ;;
        pnpm\ (add|install|i|install-test|it)|bun\ (add|a|install|i)) action=install ;;
        npm\ (cit|sit|install-ci-test|clean-install-test|isntall-clean)|bun\ ci) action=ci ;;
        (npm|pnpm)\ (ci|ic|clean-install|install-clean)) action=ci ;;
        pnpm\ (recursive|multi|m)) ;;  # la orden es la palabra que sigue
        npm\ (exec|x)|pnpm\ dlx|bun\ x) action=exec ;;
        npm\ (create|init|innit)|pnpm\ create|bun\ (create|c)) action=init ;;
        *)
          if [[ -z $after_option || $program != pnpm || -n ${(M)orders:#$word} ]]; then
            return
          fi ;;
      esac
    elif [[ $action == install ]]; then
      packages+=("$word")
    elif [[ $action != ci ]]; then
      # Lo que sigue al primero son argumentos del programa, pero npm todavía busca opciones hasta el --
      [[ -n $first || -n $ate && $word == (true|false) ]] || first=$word
      [[ $program == npm || -n $ate ]] || break
      ate=
    fi
    after_option=
  done
  case $action in
    exec) kind=(--exec) packages=("${named[@]:-$first}") ;;  # con --package, el primero ya es la orden
    init) kind=(--exec --init) packages=("$first") ;;
  esac
  packages=(${packages:#})
  [[ $everywhere != no ]] || everywhere=
  (( count == 1 )) || project=  # otra opción le puede quitar a la orden el --help
  if [[ $action == (install|ci) && -z $project$everywhere ]]; then
    kind=(--project)
    (( ! $#packages )) || kind+=(--named)
    [[ $program == pnpm ]] || hooks=
  else
    scripts= hooks= as_is= alone=
  fi
  if [[ $program == (npm|npx) ]]; then
    if [[ -n $everywhere ]]; then folder=(--folder=/); elif (( $#folder )); then folder+=(--exact); fi
  else
    alone=
    (( $#folder )) || folder=($renamed)  # para pnpm, --prefix es otro nombre de --dir, que le gana
  fi
  kind+=($age $written $folder $alone $scripts $hooks $as_is)
}

# _npm_guard_look ARGUMENTO…: corre npm-guard.py, y deja en _npm_guard_seen lo que vio de un proyecto donde yarn puede cambiar
# archivos suyos. Queda en la memoria de la Terminal, donde lo que corre con yarn no lo puede cambiar. Con yarn 1, en
# _npm_guard_filter deja cómo abrir su filtro (los días, el registro, los certificados, el proxy y los paquetes que pueden ser
# privados), y en _npm_guard_scripts, las opciones de yarn_scripts.py.
function _npm_guard_look {
  emulate -L zsh
  local said name
  said=$(_npm_guard_python "$@")
  local -i code=$?
  for name in filter scripts; do
    [[ ${said##*$'\n'} == $name$'\t'* ]] || continue
    set -A _npm_guard_$name "${(@ps:\t:)${said##*$'\n'}#*$'\t'}"
    said=${${said%$name$'\t'*}%$'\n'}
  done
  (( $#_npm_guard_filter || code != 96 && code != 100 )) || code=0  # no llegó a decirlo
  _npm_guard_seen=$said
  return code
}

# _npm_guard_python ARGUMENTO…: corre npm-guard.py. Sale con 127 si falta Python o falta ese archivo.
function _npm_guard_python {
  emulate -L zsh
  _npm_guard_start npm-guard.py "$@"
  local code=$?
  if (( code == 142 )); then  # se le acabó el tiempo
    local did=instaló
    [[ $1 != yarn ]] || did=corrió  # puede ser `yarn dev`
    print -ru2 -- \
      "npm-guard: leer los archivos de este proyecto tarda demasiado, y uno normal no tarda así. No se $did nada."
  fi
  return $code
}

# _npm_guard_ready ARCHIVO ARGUMENTO…: deja en `order` cómo correr ese programa de Python. Sale con 127 si falta Python o alguno
# de los archivos.
function _npm_guard_ready {
  emulate -L zsh
  local program=$_npm_guard_folder/$1 saved=$_npm_guard_folder/../etc/python python file
  local -a lines
  shift
  if [[ ${program:t} == npm_guard_state.py ]]; then
    [[ -f $program && -r $program ]] || return 127
  else
    for file in ${program:h}/npm-guard.py ${program:h}/{allow_list,in_force,workspaces,project,lockfiles,asked,answers,names,specs,options,yaml_text}.py \
      ${program:h}/{script_words,seals,trusted}.py \
      ${program:h}/{yarn{,_run,_order,_plan,_own,_brings,_after,_scripts,_installed,_published,_project},filter}.py \
      ${program:h}/../lib/{config_readers,store,download,advice,tasks,wait_days,own_list}.py; do
      [[ -f $file && -r $file ]] || return 127
    done
  fi
  # El Python que encontró la instalación. El archivo solo dice dónde está.
  [[ ! -f $saved || ! -r $saved ]] || lines=("${(@f)$(<$saved)}")
  python=${lines[1]-}
  if (( $#lines != 1 )) || [[ $python != /* || ! -f $python || ! -x $python ]]; then
    # Sin las herramientas de desarrollo, el de Apple abre una ventana que pide instalarlas
    /usr/bin/xcode-select -p &>/dev/null || return 127
    python=/usr/bin/python3
  fi
  order=("$python" -I -B "$program" "$@")
  # En $( … ), en un tubo o entre paréntesis, si Ctrl-Z detiene lo que corre, zsh lo puede esperar para siempre, con un
  # procesador entero. Por eso ahí no se puede detener. Un trap de zsh no sirve: se lo quita a lo que corre. El de sh, sí, pero
  # tarda unos 4 ms en arrancar, y un Ctrl-Z en ese momento todavía congela. No se encontró cómo evitarlo.
  (( ! ZSH_SUBSHELL )) || order=(/bin/sh -c 'trap "" TSTP TTIN TTOU; exec "$0" "$@"' "${order[@]}")
}

# _npm_guard_start ARCHIVO ARGUMENTO…: corre ese programa. Sale con 127 si no se puede.
function _npm_guard_start {
  emulate -L zsh
  local -a order
  _npm_guard_ready "$@" || return
  COREPACK_ENV_FILE=0 "${order[@]}" < /dev/null  # así va a correr la orden
  local code=$?
  return $(( code == 126 ? 127 : code ))
}

# --- El filtro de yarn 1 ---

# _npm_guard_open PROGRAMA ARGUMENTO…: abre filter.py, y deja en _npm_guard_words esa orden y en _npm_guard_set las variables
# con las que yarn le pregunta a él. Si no se puede, lo dice y falla.
# El filtro termina cuando se cierra _npm_guard_hold, la otra punta de su entrada, o cuando termina este zsh, su padre. Lo que
# corre en <( … ) tiene su propio grupo, y ninguna tecla le llega, menos dentro de $( … ), de un tubo o de paréntesis. La
# carpeta del informe dura lo que tarda en abrir: después, él se lee por _npm_guard_notes.
function _npm_guard_open {
  emulate -L zsh
  local days=${_npm_guard_filter[1]} registry=${_npm_guard_filter[2]} cafile=${_npm_guard_filter[3]} port= said= out folder
  local lent= had_module=
  local -a order
  ! zmodload -e zsh/system || had_module=1
  zmodload -F zsh/system b:sysopen p:sysparams
  folder=${${TMPDIR:-/tmp}%/}/npm-guard-$sysparams[pid]-$RANDOM
  {
    {
      _npm_guard_ready filter.py --days $days --registry $registry --report $folder/report ${cafile:+--cafile} $cafile &&
        builtin sysopen -r -o cloexec -u lent <(_npm_guard_lend $folder) && IFS= read -r -t 10 -u $lent out &&
        builtin sysopen -rw -o cloexec -u _npm_guard_hold $folder/in &&  # yarn no recibe ninguna de las puntas
        builtin sysopen -r -o cloexec -u out <(_npm_guard_use_proxy; exec $order < $folder/in 2> $folder/said) && {
          _npm_guard_pid=$sysparams[procsubstpid]
          IFS= read -r -t 10 -u $out port
          exec {out}<&-
          [[ $port == <1-65535> ]] && builtin sysopen -r -o cloexec -u _npm_guard_notes $folder/report || port=
        }
      [[ -n $port || ! -r $folder/said ]] || said=${"$(<$folder/said)"%%$'\n'*}
    } 2>/dev/null
  } always {
    [[ -z $lent ]] || exec {lent}<&-
    [[ -n $had_module ]] || zmodload -u zsh/system
  }
  if [[ -z $port ]]; then
    if [[ $said == 'npm-guard: '* ]]; then
      print -ru2 -- "${(V)said}"
      print -ru2 -- 'npm-guard: sin ese filtro no hay espera, así que yarn no se corre.'
    else
      print -ru2 -- 'npm-guard: no se pudo abrir el filtro que esconde las versiones muy nuevas, y sin él yarn no se corre. '\
'Repite la orden. Si vuelve a pasar, `mcg npm-guard ayuda` dice cómo seguir.'
    fi
    return 1
  fi
  _npm_guard_point http://127.0.0.1:$port "$@"
}

# _npm_guard_lend CARPETA: la crea, con el tubo por el que el filtro sabe cuándo terminar, y escribe algo cuando está. La borra
# cuando nadie lee lo que escribe: porque este zsh ya no la necesita, o porque murió. `yes` llena el tubo, y ahí espera. Es un
# sh porque lo que corre con él tampoco le hace caso a ninguna tecla.
function _npm_guard_lend {
  emulate -L zsh
  exec /bin/sh -c 'trap "" HUP INT QUIT TERM TSTP TTIN TTOU
/bin/mkdir -m 700 "$0" || exit
/usr/bin/mkfifo -m 600 "$0/in" && /usr/bin/yes
/bin/rm -f "$0/in" "$0/report" "$0/said"
/bin/rmdir "$0"' $1
}

# _npm_guard_use_proxy: pone el proxy de los archivos de la persona donde lo lee filter.py. No es una opción porque ps las
# muestra.
function _npm_guard_use_proxy {
  emulate -L zsh
  case ${_npm_guard_filter[4]} in
    '') ;;
    false) export NO_PROXY=\* ;;
    *)
      unset NO_PROXY no_proxy
      export HTTPS_PROXY=${_npm_guard_filter[4]} ;;
  esac
}

# _npm_guard_point DIRECCIÓN PROGRAMA ARGUMENTO…: lo que hace que yarn 1 pregunte ahí. La opción les gana a los archivos, y las
# variables son para `corepack use` y `corepack up`, que no la aceptan. yarn lee cada una con cualquier mayúscula. Si no
# encuentra una versión, yarn pregunta por otra, y sale bien aunque se cancele: sin preguntar falla, y se explica por qué. En
# `yarn global` y `yarn create` no le hace caso a esa opción, y pregunta: la revisión lo dice antes.
function _npm_guard_point {
  emulate -L zsh
  setopt extended_glob
  local url=$1 proxy=${_npm_guard_filter[4]} direct=${NO_PROXY:-${no_proxy-}} name
  local -a option=(--registry $url --non-interactive)
  shift
  if [[ $1 != corepack ]]; then
    _npm_guard_words=($1 $option "${@[2,-1]}")
  elif [[ $2 == (use|up) ]]; then
    _npm_guard_words=("$@")
  else
    _npm_guard_words=("${@[1,2]}" $option "${@[3,-1]}")
  fi
  [[ $direct == \* ]] || direct+=${direct:+,}127.0.0.1
  _npm_guard_set=(NO_PROXY=$direct ${no_proxy+no_proxy=$direct})
  for name in YARN_REGISTRY npm_config_registry ${(k)parameters[(I)(#i)(yarn|npm_config)_registry]}; do
    _npm_guard_set+=($name=$url)
  done
  # El proxy de un archivo, yarn lo usaría también con 127.0.0.1. Queda solo para lo que se descarga
  [[ -z $proxy ]] || _npm_guard_set+=(YARN_PROXY=false YARN_HTTPS_PROXY=$proxy)
}

function _npm_guard_close {
  emulate -L zsh
  [[ -z $_npm_guard_hold ]] || exec {_npm_guard_hold}>&-
  [[ -z $_npm_guard_notes ]] || exec {_npm_guard_notes}<&-
}

# _npm_guard_say_why CÓDIGO: si falló yarn, dice si fue por el filtro, o por paquetes que pueden ser privados, y cómo seguir.
# La orden nunca se repite sola sin la espera: un proyecto podría hacer que pase. Desde 128 lo terminó una señal, como la de
# Ctrl-C. Sale con CÓDIGO.
function _npm_guard_say_why {
  emulate -L zsh
  local -a order=(--explain /dev/fd/3) names=(${_npm_guard_filter[5,-1]})
  [[ $_npm_guard_step == order ]] && (( $1 < 128 )) || return $1
  if builtin kill -0 $_npm_guard_pid 2>/dev/null; then
    (( ! $#names )) || order=(--private /dev/fd/3 "${(@)_npm_guard_filter[2,3]}" $names)
    local -x HTTPS_PROXY=${HTTPS_PROXY-} NO_PROXY=${NO_PROXY-} no_proxy=${no_proxy-}  # en un ( … ), Ctrl-Z congelaría un tubo
    _npm_guard_use_proxy
    _npm_guard_start filter.py "$order[@]" 3<&$_npm_guard_notes
  else
    print -ru2 -- 'npm-guard: el filtro que esconde las versiones muy nuevas se cerró antes que yarn. Repite la orden.'
  fi
  return $1
}

# _npm_guard_explain PROGRAMA CÓDIGO REVISIÓN: si npm se negó por scripts sin aprobar, explica cómo seguir. También con el yarn
# 2 que no entiende ~/.yarnrc.yml, si la revisión lo encontró. Sale con CÓDIGO.
function _npm_guard_explain {
  emulate -L zsh
  local -a logs
  if (( $3 & 16 )); then
    print -ru2 -- "npm-guard: yarn 2 se detiene si encuentra una opción que no conoce, como «npmMinimalAgeGate» en "\
"~/.yarnrc.yml. Si es por eso, hay dos salidas: subir el proyecto a yarn 3 o más nuevo, o quitar esa línea y marcar el "\
"aviso como revisado."
  fi
  [[ $1 != npm ]] || logs=(${HOME-}/.npm/_logs/*-debug-0.log(N.om[1]))
  logs=($^logs(Nms-60))  # solo si es de ahora
  if (( $#logs )) && /usr/bin/grep -q ESTRICTALLOWSCRIPTS -- $logs 2>/dev/null; then
    print -ru2 -- '
npm-guard: npm frenó la instalación porque esos paquetes quieren ejecutar código al instalarse.
  · Si confías en ellos y lo necesitan (compilan o descargan un binario): mcg npm-guard permitir <paquete>
  · Para instalar sin ejecutar ningún script de instalación: repite el comando con --ignore-scripts'
  fi
  return $2
}

# --- La orden npm-guard ---

# Las versiones más viejas que entienden las protecciones. También las usa install/setup-user.zsh.
typeset -gA _npm_guard_minimum=(npm 11.19 pnpm 11 bun 1.3)

# _npm_guard_outdated PROGRAMA VERSIÓN: si esa versión no entiende las protecciones, lo dice. Si las entiende, falla.
function _npm_guard_outdated {
  emulate -L zsh
  local -A update=(npm 'npm install -g npm@11' pnpm 'pnpm self-update' bun 'bun upgrade')
  local -a has=(${(s:.:)2}) needs=(${(s:.:)_npm_guard_minimum[$1]} 0)
  (( has[1] < needs[1] || ( has[1] == needs[1] && has[2] < needs[2] ) )) || return 1
  print -r -- "$1 $2 no entiende estas protecciones: hace falta la ${_npm_guard_minimum[$1]} o una más nueva. Para actualizarlo: ${update[$1]}"
}

# _npm_guard_program_state PROGRAMA: deja en REPLY su nombre y su versión. Si no está, o es tan viejo que no entiende
# las protecciones, lo dice y falla.
function _npm_guard_program_state {
  emulate -L zsh
  setopt extended_glob
  local version
  if (( ! ${+commands[$1]} && ! ${+functions[__npm_guard_their_$1]} )); then
    print -r -- "$1: no está instalado"
    return 1
  fi
  version=$(_npm_guard_outside $1 --version 2>/dev/null)
  version=${version##*$'\n'}
  if [[ $version != <0-9999>.<0-9999>.[0-9A-Za-z.+-]## ]]; then
    print -r -- "$1: no se pudo ver la versión"
    return 1
  fi
  ! _npm_guard_outdated $1 $version || return 1
  REPLY="$1 $version"
}

# _npm_guard_outside PROGRAMA ARGUMENTO…: lo corre fuera de cualquier proyecto, porque los archivos de un proyecto les
# ganan a los de la persona: el .npmrc de un repositorio ajeno elegiría qué se permite, y hasta dónde se guarda. Además,
# algunos gestores corren código del proyecto solo con iniciar.
function _npm_guard_outside {
  emulate -L zsh
  ( builtin cd -q / && _npm_guard_call "$@" )
}

# _npm_guard_allowed: deja en `list` los paquetes permitidos que dice el archivo de la persona, que es donde los guarda
# `npm config set --location=user`. No se le preguntan a npm, porque responde el valor que gana: también cuentan las
# variables. Falla si el archivo no se puede leer o no se entiende.
function _npm_guard_allowed {
  emulate -L zsh
  local file text
  file=$(_npm_guard_outside npm config get userconfig 2>/dev/null) || return
  text=$(_npm_guard_python --allowed "${file##*$'\n'}") || return
  list=(${(f)text})
}

# _npm_guard_setup GESTOR: deja en `wait` la espera que puso la persona, y en `changed`, para mostrarlo, lo que cambia en
# esta carpeta.
function _npm_guard_setup {
  emulate -L zsh
  local text
  wait='no se pudo ver' changed=()
  text=$(_npm_guard_python --setup $1 2>/dev/null) || return
  changed=("${(@f)text}")
  wait=$changed[1]
  shift changed
  (( ! $#changed )) || changed=("  en esta carpeta, ${^changed[@]}")
}

# Una vez por orden, nunca en mitad de una instalación. Si hay dudas, se revisa.
function _npm_guard_disabled {
  emulate -L zsh
  [[ -f "$HOME/Library/Application Support/MacCodeGuard/npm-guard-state" ]] || return 1
  local value
  value=$(_npm_guard_start ../lib/npm_guard_state.py state) || return 1
  [[ $value == off ]]
}

function _npm_guard_state {
  emulate -L zsh
  local REPLY key value wait
  local -a keys list mine changed
  if _npm_guard_program_state npm; then
    keys=(min-release-age strict-allow-scripts allow-git allow-remote allow-scripts)
    mine=("${(@f)$(_npm_guard_outside npm config get $keys 2>/dev/null)}")  # una línea CLAVE=VALOR por cada una
    local -A values
    for key in $keys; do
      value=${${(M)mine:#$key=*}[1]-}
      values[$key]=${${value#*=}:#(null|undefined)}
    done
    print -r -- "$REPLY (~/.npmrc):"
    case $values[min-release-age] in
      1) value='1 día' ;;
      <1->) value="$values[min-release-age] días" ;;
      *) value=ninguna ;;
    esac
    print -r -- "  edad mínima de versiones: $value"
    if [[ $values[strict-allow-scripts] == true ]]; then value=sí; else value=no; fi
    print -r -- "  scripts solo de paquetes permitidos: $value"
    print -r -- "  dependencias git/URL solo si las pide el proyecto: $values[allow-git] / $values[allow-remote]"
    if _npm_guard_allowed; then value=${(j:, :)list}; else value='no se pudo leer la lista'; fi
    print -r -- "  permitidos: $value"
    _npm_guard_setup npm
    (( ! $#changed )) || print -rl -- $changed
  fi
  if _npm_guard_program_state pnpm; then
    _npm_guard_setup pnpm
    print -rl -- "$REPLY: edad mínima: $wait (scripts de dependencias bloqueados por defecto)" $changed
  fi
  if _npm_guard_program_state bun; then
    _npm_guard_setup bun
    print -rl -- "$REPLY: edad mínima: $wait (scripts solo de su lista de confianza)" $changed
  fi
  # A yarn no se le pregunta la versión: correría el que trae el proyecto. La dicen los archivos
  if _npm_guard_disabled; then
    print -r -- 'npm-guard: apagado. Yarn 1 no tiene filtro ni control de scripts. Para encenderlo: mcg npm-guard enable'
    return 0
  fi
  if (( ${+commands[yarn]} || ${+functions[__npm_guard_their_yarn]} )); then
    _npm_guard_setup yarn
    print -rl -- "yarn${${wait#yarn}/#no se/: no se}" $changed
  else
    print -r -- 'yarn: no está instalado'
  fi
  print -r -- 'npm-guard: encendido (preferencia guardada)'
  if [[ ${NPM_GUARD-} == off ]]; then
    print -r -- 'revisión antes de instalar: APAGADA (NPM_GUARD=off)'
  elif _npm_guard_python npm --report; then  # sin paquetes no revisa nada
    print -r -- 'revisión antes de instalar: activa'
  else
    print -r -- 'revisión antes de instalar: NO FUNCIONA (no se encontró Python o npm-guard.py)'
  fi
}

# _npm_guard_order npm-guard ARGUMENTO…
function _npm_guard_order {
  emulate -L zsh
  shift
  local order=${1-} name code
  local -a list kept  # `list` es de _npm_guard_allowed, que lo llena en el chequeo previo
  (( $# == 0 )) || shift
  if [[ $order == (revisar|check|permitir|allow|quitar|remove) && -z ${(M)@:#[^-]*} ]]; then
    print -ru2 -- "uso: mcg npm-guard $order <paquete>…"
    return 2
  fi
  if [[ $order == (confiar|trust) && ( $# -gt 1 || ${1-npm} != (npm|pnpm|bun|yarn) ) ]]; then
    print -ru2 -- "uso: mcg npm-guard $order [npm|pnpm|bun|yarn]"
    return 2
  fi
  if [[ $order == (proyectos|projects|enable|disable|estado|status) && $# -gt 0 ]]; then
    print -ru2 -- "uso: mcg npm-guard $order"
    return 2
  fi
  if [[ $order == (olvidar|forget) && ( $# -gt 1 || $# -eq 1 && $1 == (|-*) ) ]]; then
    print -ru2 -- "uso: mcg npm-guard $order [carpeta]"
    return 2
  fi
  if [[ $order == (permitir|allow|quitar|remove) ]]; then
    if ! _npm_guard_allowed; then
      print -ru2 -- 'npm-guard: no se pudo leer qué paquetes tienes permitidos, así que la lista no cambió.'
      return 1
    fi
  fi
  case $order in
    enable|disable)
      _npm_guard_start ../lib/npm_guard_state.py "$order" || {
        print -ru2 -- 'npm-guard: no se pudo cambiar la preferencia.'
        return 1
      }
      if [[ $order == disable ]]; then
        print -r -- 'npm-guard: apagado. Sin revisión automática, Yarn 1 no espera y puede ejecutar los scripts de todos los paquetes.'
      else
        print -r -- 'npm-guard: encendido.'
      fi ;;
    revisar|check)
      _npm_guard_python npm --report -- "$@"
      code=$?
      if (( code == 127 )); then
        print -ru2 -- 'npm-guard: no se encontró Python o npm-guard.py, así que no se revisó nada.'
        return 1
      fi
      print -r -- 'npm-guard: revisión terminada (no se instaló nada).'
      return $code ;;
    confiar|trust)
      _npm_guard_python ${1:-auto} --project --trust
      code=$?
      if (( code == 127 )); then
        print -ru2 -- 'npm-guard: no se encontró Python o npm-guard.py, así que no se revisó nada.'
        return 1
      fi
      return $code ;;
    proyectos|projects)
      _npm_guard_python npm --projects
      code=$?
      (( code != 127 )) || print -ru2 -- 'npm-guard: no se encontró Python o npm-guard.py, así que no se leyó la lista.'
      return $(( code == 127 ? 1 : code )) ;;
    olvidar|forget)
      _npm_guard_python npm --forget "$@"
      code=$?
      (( code != 127 )) || print -ru2 -- 'npm-guard: no se encontró Python o npm-guard.py, así que no se quitó nada.'
      return $(( code == 127 ? 1 : code )) ;;
    permitir|allow)
      _npm_guard_python npm --permit "$@"
      code=$?
      (( code != 127 )) || { print -ru2 -- 'npm-guard: no se encontró Python o npm-guard.py, así que la lista no cambió.'
        return 1; }
      return $code ;;
    quitar|remove)
      _npm_guard_python npm --unpermit "$@"
      code=$?
      (( code != 127 )) || { print -ru2 -- 'npm-guard: no se encontró Python o npm-guard.py, así que la lista no cambió.'
        return 1; }
      return $code ;;
    estado|status|'') _npm_guard_state ;;
    *) print -r -- 'npm-guard revisa los paquetes que nombras antes de que npm, npx, pnpm, pnpx, pn, pnx, bun, bunx, yarn,
yarnpkg o corepack los descarguen, y te pregunta la primera vez que instalas un proyecto.
Es un subcomando de mac-code-guard: mcg hace lo mismo y es más corto.

  mcg npm-guard revisar <paquete>…   solo revisa, sin instalar
  mcg npm-guard confiar              revisa el proyecto de esta carpeta y te pregunta si confías en él, sin instalar
  mcg npm-guard proyectos            muestra los proyectos en que confías
  mcg npm-guard olvidar [carpeta]    quita ese proyecto de la lista, o el de esta carpeta
  mcg npm-guard permitir <paquete>…  deja que npm y yarn 1 ejecuten sus scripts de instalación
  mcg npm-guard quitar <paquete>…    lo saca de esa lista
  mcg npm-guard enable               enciende npm-guard
  mcg npm-guard disable              apaga npm-guard hasta reactivarlo, incluido el filtro de Yarn 1
  mcg npm-guard estado (o status)    protecciones activas y paquetes permitidos
  yarn add x --no-time-gate          con yarn, instala aunque la versión sea muy nueva
  NPM_GUARD=off npm install x        salta la revisión una vez (o: command npm install x)' ;;
  esac
}

# --- Al cargar ---

_npm_guard_settle
_npm_guard_wrap_siblings

if (( ${#_npm_guard_options[@]} )); then 'builtin' 'setopt' "${_npm_guard_options[@]}"; fi
unset _npm_guard_options _npm_guard_name
