# El envoltorio de root que aplica las listas: apply-lists.zsh. Lo que hace list_update.py está en test_list_update.py.
#
# El Python es simulado, y el entorno que le llega se mira con env. Así se ve que usa el de etc/python, con -I -B y sin
# nada de quien abrió el programa.

# protected: una copia de lo que corre como administrador, en $COPY. Su Python es $T/bin/python, simulado.
protected() {
  make_home
  mkdir -p "$T/evil"
  COPY="${T:A}/l'été dev"  # usa su ruta sin enlaces, y /var, donde está $TMPDIR, es uno
  mkdir -p "$COPY/"{lib,etc}
  cp "$REPO/src/apply-lists.zsh" "$COPY"
  cp "$REPO/src/lib/lists_store.py" "$COPY/lib"
  print -r -- "$T/bin/python" > "$COPY/etc/python"
}

# run_protected ARGUMENTO…: con un entorno que elige cualquiera. Así tampoco sale el de quien corre la prueba.
run_protected() {
  print 'echo evil' | tee "$T/evil/.zshenv" "$T/evil/.zshrc" > "$T/evil/print"
  CODE=0
  OUT=$(env -i HOME="$T/evil" ZDOTDIR="$T/evil" FPATH="$T/evil" MODULE_PATH="$T/evil" PATH="$T/evil:$T/bin" IFS=/a \
    MACGUARD_TEST_ROOT="$T" ROOT_DIR="$T/evil" HERE="$T/evil" PYTHON="$T/evil/python" \
    PYTHONPATH="$T/evil" DYLD_INSERT_LIBRARIES="$T/evil/x" /bin/zsh -f "$COPY/apply-lists.zsh" "$@" 2>&1) || CODE=$?
}

test_root_program_ignores_environment_and_returns_the_python_code() {
  protected
  script python 'for word; do printf "[%s]" "$word"; done; echo; env; exit 7'
  local stage="etapa a b'\$(id)"
  run_protected "$stage"
  exits 7
  [[ ${OUT%%$'\n'*} == "[-I][-B][$COPY/lib/list_update.py][apply][$stage][$COPY]" ]]
  [[ $OUT != *(evil|MACGUARD|HOME=)* ]]
}

test_root_program_rejects_options_and_wrong_usage() {
  protected
  script python "touch $T/ran; exit 0"
  run_protected
  exits 2
  says 'Uso:' 'STAGE'
  one_line
  local option
  for option in --x -x --; do
    run_protected $option
    exits 2
    says 'Uso:'
  done
  run_protected "$T/uno" --x
  exits 2
  says 'Uso:'
  run_protected "$T/uno" "$T/dos"
  exits 2
  says 'Uso:'
  run_protected ""
  exits 2
  says 'Uso:'
  [[ ! -e $T/ran ]]
}

test_root_program_needs_its_python() {
  protected
  script python "touch $T/ran; exit 0"
  local content
  for content in '' "$T/bin/no-existe" "$T/evil" $'x\ny'; do
    print -r -- "$content" > "$COPY/etc/python"
    run_protected "$T/uno"
    exits 3
    one_line
    says 'No se cambió nada' 'Vuelve a instalarlo'
  done
  rm "$COPY/etc/python"
  run_protected "$T/uno"
  exits 3
  one_line
  [[ ! -e $T/ran ]]
}
