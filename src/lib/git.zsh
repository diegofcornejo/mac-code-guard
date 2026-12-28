# Cómo se corre git en el clon de la persona, con sus credenciales. Se carga después de common.zsh.
#
# git corre los programas que diga la configuración de la persona. Por eso nada de esto se carga en la vigilancia, que
# tiene Acceso total al disco. Aquí nunca pregunta nada, siempre termina, y lo que escribe en sus errores no se muestra.
#
# Quien lo usa carga zsh/zselect y EPOCHREALTIME, pone CLONE, la carpeta temporal en WORK y la hora límite en DEADLINE, y
# al salir corre `stop`.

PATH+=:/opt/homebrew/bin:/usr/local/bin  # ahí está gh, que les da a muchos las credenciales. Al final: gana el sistema

WORK=       # la carpeta temporal. Vacía desde ya: al salir se borra, y la Terminal puede traer una variable así
SSH=ssh     # el core.sshCommand de la persona, si tiene
REASON=     # por qué no se pudo: offline, slow, access, missing, forbidden, version, locked, hidden u otro motivo
RUNNING=0   # el programa que está corriendo
# Hasta qué hora puede seguir la búsqueda. Contar esperas no sirve: launchd la corre en segundo plano, y ahí macOS las
# alarga varias veces.
typeset -F DEADLINE=0

# Solo esto recibe git. Con las variables GIT_* de afuera usaría otro repositorio, y ninguno puede preguntar nada.
ENVIRONMENT=(PATH="$PATH" LC_ALL=C GIT_TERMINAL_PROMPT=0 GIT_ASKPASS= SSH_ASKPASS_REQUIRE=never GCM_INTERACTIVE=never)
for name in HOME USER TMPDIR SSH_AUTH_SOCK; do
  (( ! ${(P)+name} )) || ENVIRONMENT+=("$name=${(P)name}")
done

# run ORDEN…: la corre en el tiempo que queda. Deja lo que imprime en $WORK/output y sus errores en $WORK/errors.
# Va en su propia sesión: así no tiene una Terminal donde preguntar, y se puede terminar con todo lo que abrió.
run() {
  local code=0
  /usr/bin/env -i "${ENVIRONMENT[@]}" GIT_SSH_COMMAND="$SSH -o BatchMode=yes -o ConnectTimeout=15" \
    "$PYTHON" -I -B -c 'import os, sys; os.setsid(); os.execvp(sys.argv[1], sys.argv[1:])' "$@" \
    < /dev/null > "$WORK/output" 2> "$WORK/errors" &
  RUNNING=$!
  while kill -0 $RUNNING 2>/dev/null; do
    if (( EPOCHREALTIME >= DEADLINE )); then
      stop
      REASON=slow
      return 1
    fi
    zselect -t 2
  done
  wait $RUNNING || code=$?
  RUNNING=0
  return code
}

# stop: termina lo que esté corriendo. Primero con TERM, para que git borre sus archivos .lock: con uno olvidado, el
# siguiente «git pull» de la persona fallaría.
stop() {
  local signal
  local -F deadline
  (( RUNNING )) || return 0
  for signal in TERM KILL; do
    kill -$signal -- -$RUNNING $RUNNING 2>/dev/null
    deadline=$(( EPOCHREALTIME + 2 ))
    while (( EPOCHREALTIME < deadline )); do
      kill -0 -- -$RUNNING 2>/dev/null || break 2
      zselect -t 10
    done
  done
  RUNNING=0
}

# explain MOTIVO: deja en REASON por qué falló git, según sus errores. Si no se reconocen, es MOTIVO.
# Ese texto no se muestra ni se guarda nunca: puede traer la dirección del repositorio con una clave.
explain() {
  [[ $REASON != slow ]] || return 0
  read_start "$WORK/errors" 16384
  case ${(L)${REPLY//"$CLONE"/}} in  # el nombre de una carpeta no es un motivo
    *"lock': file exists"*|*'cannot lock ref '*(' but expected '|'reference already exists')*|\
    *'cannot lock references'*) REASON=locked ;;
    *'permission denied ('*|*"' not found"*|*'repository not found'*|*'authentication failed'*|*'saml sso'*|\
    *'could not read username'*|*'could not read password'*|*'returned error: 40'[13]*) REASON=access ;;
    *'could not resolve'*|*'connect to '*|*'connection '(refused|reset|closed)*|*'timed out'*|*'is unreachable'*|\
    *'network is down'*|*'no route to host'*|*'ssl_error_syscall'*|*'hung up unexpectedly'*|*'early eof'*|\
    *'returned error: 5'*) REASON=offline ;;
    *'operation not permitted'*|*'permission denied'*) REASON=forbidden ;;
    *'not a git repository'*) REASON=missing ;;
    *"couldn't find remote ref"*) REASON=version ;;
    *) REASON=$1 ;;
  esac
}

# open_clone: comprueba que CLONE sea un repositorio que se puede leer, y toma su configuración de ssh. Si no, sale con
# 1 y deja en REASON por qué.
open_clone() {
  # Si macOS no deja leer la carpeta, git diría que no es un repositorio.
  if ! run /bin/ls -- "$CLONE/.git"; then
    [[ -n $REASON ]] || REASON=missing
    # Solo cuenta cómo termina el error, porque antes trae la ruta.
    [[ $(<"$WORK/errors") != *': '(Operation not permitted|Permission denied) ]] || REASON=forbidden
    return 1
  fi
  # Con un .git dañado, git busca en las carpetas de arriba y usaría otro repositorio.
  run git -C "$CLONE" rev-parse --show-prefix || { explain other; return 1 }
  [[ -z $(<"$WORK/output") ]] || { REASON=missing; return 1 }
  ! run git -C "$CLONE" config --get core.sshCommand || SSH=${$(<"$WORK/output"):-ssh}
}

# ask ORDEN…: git en el clon, sin escribir nada en él. Deja su respuesta en REPLY.
# Solo ls-remote sale a la red. En las demás, si al clon le falta algo, git lo traería de donde diga el clon, con su ssh y sus
# hooks. Un git viejo no conoce GIT_NO_LAZY_FETCH: para ese están GIT_ALLOW_PROTOCOL y core.hooksPath.
# Lo demás es para que el clon no lo engañe: con otro commit en lugar del suyo, o con la fecha de un archivo.
ask() {
  local -a ENVIRONMENT=("${ENVIRONMENT[@]}")
  [[ $1 == ls-remote ]] || ENVIRONMENT+=(GIT_NO_LAZY_FETCH=1 GIT_ALLOW_PROTOCOL=none)
  REASON=
  run git -C "$CLONE" --no-optional-locks --no-replace-objects -c core.fsmonitor=false -c core.hooksPath=/dev/null \
    -c core.checkStat=default -c core.trustctime=true "$@" || { explain other; return 1 }
  REPLY=$(<"$WORK/output")
}

# shows_changes: va antes de preguntar por los cambios con `ask status`. Sale con 1 si git correría un programa que diga el clon,
# o si puede haber un cambio que no muestra: entonces no se sabe si cambió.
shows_changes() {
  setopt local_options extended_glob
  local -a found
  # Un filtro corre con cada archivo. Los que puso la persona en su propia configuración, como git-lfs, no son del clon. Pero
  # git-lfs corre también lo que digan las opciones lfs.* del clon.
  ask config --list --show-scope --name-only || return
  found=(${(M)${(f)REPLY}:#(local|worktree)$'\t'(filter.*|lfs.*|core.worktree|core.attributesfile)})
  found=(${found:#(local|worktree)$'\t'lfs.repositoryformatversion})  # git-lfs la escribe solo, y no nombra ningún programa
  # Los atributos que solo tiene este clon también esconden un cambio. Uno vacío o con solo comentarios, no.
  ask rev-parse --git-path info/attributes || return
  [[ $REPLY == /* ]] || REPLY=$CLONE/$REPLY
  read_file "$REPLY"
  case $? in
    0) found+=(${${(f)REPLY}:#[[:space:]]#(|\#*)}) ;;
    1) ;;  # no hay
    *) found+=(attributes) ;;
  esac
  # Los marcados con skip-worktree o assume-unchanged salen con S o con una minúscula, y un submódulo es del tipo 160000.
  ask ls-files -v -s || return
  found+=(${(M)${(f)REPLY}:#([a-zS]|?' 160000 ')*})
  # Y git nunca muestra lo que está dentro de una carpeta .git, pero build.zsh la copiaría.
  found+=("$CLONE/"(src|install|launchd|app)/**/.[gG][iI][tT](DN))
  (( $#found )) || return 0
  REASON=hidden
  return 1
}

# installed_changes: deja en REPLY lo que cambió en lo que se instala, también un archivo nuevo que git ignora: se instalaría sin
# estar en el commit. No cuentan los nuevos que build.zsh quita. Falla como `ask`.
installed_changes() {
  setopt local_options extended_glob
  local line
  local -a changes
  ask status --porcelain --untracked-files=all --ignored -- src install launchd app VERSION || return
  for line in ${(f)REPLY}; do
    [[ $line == ('!!'|'??')' '* && ${${line%/}:t} == (.DS_Store|(#i)__pycache__|(#i)*.pyc) ]] || changes+=("$line")
  done
  REPLY=${(F)changes}
}
