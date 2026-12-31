# Pruebas de la orden --analyze-repo en la Terminal, y de que el resto sigue igual sin motor.
#
# No corre el motor: repos/analyze.py arma sus servicios sin Colima y dice cómo descargarlo. Aquí se
# comprueba el código de salida y los mensajes, y que las demás órdenes siguen funcionando.

test_analyze_repo_without_motor() {
  make_home
  guard --analyze-repo github.com/a/b
  exits 3
  says 'No hay un motor para analizar repositorios'
}

test_analyze_repo_without_motor_names_no_engine() {
  make_home
  guard --analyze-repo github.com/a/b
  exits 3
  says 'No hay un motor para analizar repositorios'
  if [[ $OUT == *Usando* ]]; then
    print -r -- "Nombró un motor sin tenerlo: $OUT"
    return 1
  fi
}

test_analyze_repo_rejects_a_bad_address() {
  make_home
  guard --analyze-repo esto-no-es-una-dirección
  exits 3
  says 'copia la de la página principal del repositorio'
}

test_analyze_repo_accepts_install_flag() {
  make_home
  guard --analyze-repo github.com/a/b --install
  exits 3
  says 'No hay un motor para analizar repositorios'
}

test_analyze_repo_accepts_review_package_code_flag() {
  make_home
  guard --analyze-repo github.com/a/b --review-package-code
  exits 3
  says 'No hay un motor para analizar repositorios'
  guard --analyze-repo github.com/a/b --review-package-code --install
  exits 3
  says 'No hay un motor para analizar repositorios'
}

test_analyze_repo_wrong_flag_is_usage() {
  make_home
  guard --analyze-repo github.com/a/b --force
  exits 2
}

test_other_commands_work_without_motor() {
  make_home
  guard --version
  exits 0
  guard --help
  exits 0
  says --analyze-repo
}
