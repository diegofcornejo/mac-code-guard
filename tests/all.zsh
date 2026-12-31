#!/bin/zsh -f
# Corre todas las pruebas en paralelo (entre 3 y 6 minutos): zsh tests/all.zsh
# Sale con 1 si algo falla o si no se corrieron todas.
#
# Trabaja sobre una copia temporal del repositorio. Los archivos con más de 30 pruebas se reparten
# en partes (4 las de Python y 8 las de zsh), y corren 8 partes a la vez como máximo, cada una con los límites de run.zsh.
# El archivo repartido se queda en la copia, porque otros lo importan o lo leen. No corre: cada parte se pide con su
# nombre entero.

repo=${0:A:h:h}
out=$(mktemp -d "${TMPDIR:-/tmp}/mac-code-guard-all.XXXXXX") || exit 1
copy=$out/copy
mkdir "$copy"
(cd "$repo" && git ls-files -co --exclude-standard -z | xargs -0 tar cf -) | tar xf - -C "$copy" || exit 1

typeset -A expected ran
typeset -a parts
integer shards shard
# Primero las que más tardan, para que ninguna se quede sola al final.
typeset -U files=("$copy"/tests/test_{bar,launcher,guard}.zsh(N) "$copy"/tests/test_*.zsh "$copy"/tests/test_*.py)
for file in $files; do
  name=${${file:t:r}#test_} ext=${file:e}
  if [[ $ext == py ]]; then
    total=$(grep -cE '^    def test_' "$file")
  else
    total=$(grep -cE '^test_[A-Za-z0-9_]+ *\(\)' "$file")
  fi
  expected[$name.$ext]=$total
  if (( total <= 30 )); then
    parts+=("$name.$ext")
    continue
  fi
  shards=4
  [[ $ext == py ]] || shards=8
  for (( shard = 0; shard < shards; shard++ )); do  # cada parte es el archivo completo, y al final deja una de cada `shards` pruebas
    parts+=("${name}__$shard.$ext")
    {
      cat "$file"
      if [[ $ext == py ]]; then
        print -r -- "

import unittest

def load_tests(loader, tests, pattern):
    cases = []
    def walk(suite):
        for item in suite:
            walk(item) if isinstance(item, unittest.TestSuite) else cases.append(item)
    walk(tests)
    own = [case for case in cases if type(case).__module__ == __name__]  # las de una clase importada corren en su archivo
    return unittest.TestSuite(own[$shard::$shards])"
      else
        print -r -- "
_names=(\${(ok)functions[(I)test_*]})
for (( _i = 1; _i <= \$#_names; _i++ )); do (( _i % $shards == $shard )) || unfunction \"\$_names[_i]\"; done"
      fi
    } > "$copy/tests/test_${name}__$shard.$ext"
  done
done

# El turno para compilar, de tests/build.zsh, y la carpeta con lo compilado, que comparten las partes de test_bar.zsh.
export MACGUARD_COMPILE_TURN=$out/compiling MACGUARD_BUILT=$out/built
mkdir "$MACGUARD_BUILT" || exit 1
: > "$MACGUARD_COMPILE_TURN"
print -rl -- $parts | xargs -P 8 -I '{}' /bin/zsh -f -c '
  zsh "$1/tests/run.zsh" "$3" > "$2/$3.txt" 2>&1
  print $? > "$2/$3.code"' _ "$copy" "$out" '{}'

typeset -i failed=0
for part in $parts; do
  base="${${part:r}%__[0-7]}.${part:e}"
  if [[ $(<"$out/$part.code") != 0 ]]; then
    failed=1
    print -r -- "FALLA $part: exit $(<"$out/$part.code"), ver $out/$part.txt"
  fi
  if [[ $part == *.py ]]; then
    count=$(sed -nE 's/^Ran ([0-9]+) tests?.*/\1/p' "$out/$part.txt")
  else
    count=$(grep -cE '^(ok|FALLA) ' "$out/$part.txt")
  fi
  ran[$base]=$(( ${ran[$base]:-0} + ${count:-0} ))
done
for name in ${(ok)expected}; do
  print -r -- "$name: $ran[$name] de $expected[$name] pruebas"
  [[ $ran[$name] == $expected[$name] ]] || failed=1
done
rm -rf "$copy" "$MACGUARD_BUILT"
(( failed )) || rm -rf "$out"
exit $failed
