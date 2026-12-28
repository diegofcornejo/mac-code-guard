#!/bin/zsh -f
# Corre las pruebas: tests/run.zsh [filtro]. El filtro es parte del nombre del archivo o, con su extensión,
# el nombre entero después de test_: «store» o «store.py».
# Para correrlas todas es más rápido tests/all.zsh, que las reparte en paralelo.
# Sale con 1 si algo falla o si el filtro no encuentra pruebas.
#
# Límites, para que una prueba mala no se lleve la Mac por delante:
#   MACGUARD_TEST_TIMEOUT      segundos para toda la corrida (600); al pasarse sale con 124
#   MACGUARD_TEST_MAX_RSS_MB   memoria de cada proceso (1024); al pasarse sale con 125
# El compilador de Swift de Apple tiene el doble de memoria: arma los módulos del SDK en un solo proceso de 1.2 GB,
# compile lo que compile.
# macOS no aplica RLIMIT_AS, así que la memoria se vigila con ps. Sin ps no se corre nada.

TESTS=${0:A:h}
export PYTHON=${PYTHON:-/usr/bin/python3}
typeset -i time_limit=${MACGUARD_TEST_TIMEOUT:-600}
typeset -i memory_limit=${MACGUARD_TEST_MAX_RSS_MB:-1024}
SWIFT_COMPILER=/Library/Developer/CommandLineTools/usr/bin/swift-frontend

# run_tests [filtro]
run_tests() {
  local filter=${1-}
  typeset -i ran=0 failed=0
  local file name names output
  local -a files=("$TESTS"/test_*"$filter"*.(py|zsh)(N))
  [[ ! -f $TESTS/test_$filter ]] || files=("$TESTS/test_$filter")

  for file in ${(M)files:#*.py}; do
    ran+=1
    print -r -- "== ${file:t}"
    "$PYTHON" -I -B -m unittest discover -s "$TESTS" -p "${file:t}" || failed+=1
  done

  for file in ${(M)files:#*.zsh}; do
    print -r -- "== ${file:t}"
    names=$(source "$TESTS/lib.zsh" && source "$file" && print -rl -- ${(ok)functions[(I)test_*]})
    if (( $? )) || [[ -z $names ]]; then
      print -r -- "FALLA ${file:t}: no se pudo cargar o no tiene pruebas"
      ran+=1 failed+=1
      continue
    fi
    for name in ${(f)names}; do
      ran+=1
      # Subshell propia: la prueba se corta en el primer comando que falle.
      # No puede ir dentro de un `if`, porque eso apaga err_exit.
      output=$(
        exec 2>&1
        source "$TESTS/lib.zsh"
        source "$file"
        trap 'print -r -- "falló en ${(%):-%N, línea %i}"' ZERR
        setopt err_exit
        $name
      )
      if (( $? )); then
        failed+=1
        print -r -- "FALLA $name"
        [[ -n $output ]] && print -r -- "$output"
      else
        print -r -- "ok    $name"
      fi
    done
  done

  if (( ! ran )); then
    print -ru2 -- "No hay pruebas que coincidan con «$filter»"
    return 1
  fi
  (( ! failed ))
}

if [[ ${1-} == --inner ]]; then
  run_tests "${2-}"
  exit
fi

typeset -i caller         # grupo de quien llamó, que puede ser su Terminal: nunca se mata
typeset -i run=0 standby=0 limit
typeset -aU groups        # grupos de la corrida, para alcanzar a los que quedan huérfanos

# Imprime «pid grupo KB compilador» de cada proceso vivo de la corrida: los descendientes y los
# de sus grupos, que siguen ahí aunque su padre haya muerto. Falla si ps no responde,
# porque una lista vacía significaría que ya no queda nada.
# De un proceso que está terminando, ps solo sabe el nombre y lo muestra entre paréntesis.
run_processes() {
  ps -axo pid=,ppid=,pgid=,rss=,stat=,comm= 2>/dev/null |
    awk -v groups="$groups" -v caller=$caller -v run=$run \
      -v compiler="$SWIFT_COMPILER" -v ending="(${SWIFT_COMPILER:t})" '
    BEGIN { n = split(groups, list, " "); for (i = 1; i <= n; i++) group[list[i]] = 1 }
    { parent[$1] = $2; pgid[$1] = $3; rss[$1] = $4; stat[$1] = $5; compiles[$1] = ($6 == compiler || $6 == ending) }
    END {
      if (!NR) exit 1
      delete group[caller]
      do {
        grew = 0
        for (pid in parent)
          if (!(pid in member) && (pid == run || (pgid[pid] in group) || (parent[pid] in member))) {
            member[pid] = 1; grew = 1
            if (pgid[pid] != caller) group[pgid[pid]] = 1
          }
      } while (grew)
      for (pid in member) if (stat[pid] !~ /Z/) print pid, pgid[pid], rss[pid], compiles[pid]
    }'
}

# Mata la corrida completa. Repite porque un proceso puede crear otro mientras tanto.
kill_run() {
  local processes line target
  local -a left
  repeat 50; do
    left=()
    if processes=$(run_processes); then
      for line in ${(f)processes}; do
        left+=(${${=line}[1]})
        groups+=(${${=line}[2]})
      done
    else  # sin ps, por grupos; nunca el de quien llamó
      for target in $run -${^${groups:#$caller}}; do
        kill -0 -- $target 2>/dev/null && left+=($target)
      done
    fi
    (( $#left )) || return 0
    kill -KILL -- $left 2>/dev/null
    sleep 0.1
  done
  print -ru2 -- "Quedaron procesos sin terminar: ${(j:, :)left}"
  return 1
}

# finish CÓDIGO [MENSAJE]: limpia y sale. El mensaje va al final, porque si nadie lee la
# salida, escribir falla o se queda esperando.
# No se llama desde un trap EXIT: ahí zsh 5.9 pierde el código de $(…), y un fallo de ps
# parecería una lista vacía.
finish() {
  trap '' INT TERM HUP PIPE  # la limpieza no se interrumpe
  (( run )) && kill_run
  rm -rf "$SANDBOX"
  (( standby )) && kill -KILL $standby 2>/dev/null
  [[ -n ${2-} ]] && print -ru2 -- "Corrida cancelada: $2"
  exit $1
}

# El relevo: una copia de este archivo que limpia si el supervisor muere sin pasar por
# finish (kill -9, por ejemplo). Lo nota porque cambia su proceso padre.
if [[ ${1-} == --standby ]]; then
  zmodload zsh/system
  run=$3 groups=($3) caller=$4 SANDBOX=$5
  while (( sysparams[ppid] == $2 )); do sleep 0.2; done
  finish 0
fi

caller=$(ps -o pgid= -p $$)
if (( ! caller )); then
  print -ru2 -- "No se corrió nada: ps no responde y sin él no se puede vigilar la memoria"
  exit 1
fi

# Todo lo temporal, y el HOME, viven aquí: ninguna prueba toca los datos reales.
SANDBOX=$(mktemp -d "${TMPDIR:-/tmp}/mac-code-guard-tests.XXXXXX") || exit 1
trap 'finish 129' HUP
trap 'finish 130' INT
trap 'finish 143' TERM
mkdir "$SANDBOX/home" "$SANDBOX/tmp"
export HOME="$SANDBOX/home" TMPDIR="$SANDBOX/tmp"
cd "$SANDBOX/home" || finish 1  # npm-guard lee los archivos de la carpeta actual y de las de arriba: ahí estarían los reales

# Cada copia va en su propia sesión: la corrida, para poder matarla completa sin tocar a
# quien la llamó; el relevo, para que no muera junto con el supervisor.
in_own_session=("$PYTHON" -I -B -c 'import os, sys; os.setsid(); os.execv(sys.argv[1], sys.argv[1:])'
  /bin/zsh -f "$TESTS/run.zsh")
SECONDS=0
$in_own_session --inner "${1-}" </dev/null &
run=$!
groups=($run)
$in_own_session --standby $$ $run $caller "$SANDBOX" </dev/null >/dev/null 2>&1 &
standby=$!

while kill -0 $run 2>/dev/null; do
  if (( SECONDS >= time_limit )); then
    finish 124 "pasó el límite de $time_limit s"
  fi
  if ! processes=$(run_processes); then
    finish 1 "ps dejó de responder y sin él no se puede vigilar la memoria"
  fi
  for line in ${(f)processes}; do
    fields=(${=line})
    groups+=($fields[2])
    limit=$(( memory_limit * (1 + fields[4]) ))
    if (( fields[3] > limit * 1024 )); then
      finish 125 "el proceso $fields[1] usó $(( fields[3] / 1024 )) MB y el límite es $limit MB"
    fi
  done
  sleep 0.2
done
wait $run
finish $?
