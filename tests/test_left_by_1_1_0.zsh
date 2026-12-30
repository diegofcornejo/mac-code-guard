# Lo que dejó la versión 1.1.0, leído con el código de ahora: quien actualiza no ve nada nuevo que no esté explicado.
#
# Los datos de left_by_1_1_0/ los escribió la 1.1.0, con sus propios programas, en una Mac simulada con nombres inventados.
# Después solo se cambiaron por inventados la zona horaria, el número y el instante de las carpetas, y sus rutas. No se
# corrigen a mano: son lo que hay en la Mac de quien actualiza. Ahí la persona usó la 1.1.0 más de una semana:
#   - al instalar aceptó que no protegía yarn;
#   - revisó un certificado, un programa que arranca solo y su DNS nuevo, y siguen ahí;
#   - confía en tres proyectos: de npm, de pnpm y de bun;
#   - no ha revisado una alerta que ya no se ve, dos avisos y un cambio.
# Lo único que se cambia al copiarlos es lo que depende del día y de la Mac: las fechas y las carpetas de los proyectos.

# used_mac: la Mac simulada como la dejó la 1.1.0, con lo que ella encontraba.
used_mac() {
  setup
  local left=$REPO/tests/left_by_1_1_0
  rm ~/.yarnrc.yml
  cp -R "$left/home/." ~
  mkdir -m 700 "$DATA"
  cp "$left/data/"* "$DATA"
  chmod 600 "$DATA/"*
  # El registro borra lo que pasó hace más de 90 días: el último día de los datos pasa a ser ayer. Todos se cambian a la vez,
  # porque los días nuevos pueden ser también días de los datos.
  "$PYTHON" -I -B -c 'import re, sys
from datetime import date, timedelta
day = re.compile(r"\d{4}-\d\d-\d\d(?=T)")
texts = {path: open(path, encoding="utf-8").read() for path in sys.argv[1:]}
last = max(date.fromisoformat(one) for text in texts.values() for one in day.findall(text))
moved = date.today() - timedelta(1) - last
for path, text in texts.items():
    open(path, "w", encoding="utf-8").write(day.sub(lambda one: str(date.fromisoformat(one[0]) + moved), text))' \
    "$DATA/"{events.jsonl,open.json,status.json}

  own_list ${(f)"$(<"$left/own-list")"}
  print -rl -- '0.0.0.0 mi-sitio.example' ':: mi-sitio.example' >> "$T/root/etc/hosts"
  print 'Wi-Fi|10.0.0.53' > "$T/services"
  touch "$T/root/opt/homebrew/bin/yarn"
  launch_item ~/Library/LaunchAgents/com.ejemplo.copias.plist /usr/bin/true
  launch_item ~/Library/LaunchAgents/com.ejemplo.notas.plist /usr/bin/true
  cp "$left/keychain/trust" "$T/certs"
  security_reads "$left/keychain" "$T/certs"
}

settings() { "$PYTHON" -I -B "$REPO/install/user_config.py" "$@"; }
# protect: lo que hace setup-user.zsh al actualizar. El de npm sale con 1, porque la persona agregó «before».
protect() {
  local part
  settings apply --home "$HOME" --part npm || (( $? == 1 ))
  for part in pnpm bun yarn zshrc; do settings apply --home "$HOME" --part $part; done
}

# full_check: la vigilancia da una vuelta, que es completa, y termina.
full_check() {
  print 'TICK=1 QUICK_EVERY=1 REST=1 ROUNDS=1' > "$T/overrides.zsh"
  same "$(/usr/bin/perl -e 'alarm 60; exec @ARGV' /bin/zsh -f "$REPO/src/mac-code-guard.zsh" --watch 2>&1)" ''
}

same() {
  [[ $1 == "$2" ]] && return
  print -r -- "Es:"$'\n'"$1"$'\n'"Y no:"$'\n'"$2"
  return 1
}

# read_data CÓDIGO: corre ese código de Python, con el registro en `log` y lo abierto en `open_now`.
read_data() {
  "$PYTHON" -I -B -c "import json, sys
log = [json.loads(line) for line in open(sys.argv[1] + '/events.jsonl')]
open_now = json.load(open(sys.argv[1] + '/open.json'))
$1" "$DATA"
}
opened() {
  read_data 'for key, one in sorted(open_now.items()):
    print(key, one["digest"], one["id"], one["ts"], one["level"], one["state"], one["reviewed"], one["code"])'
}
log_ids() { read_data 'print("\n".join(one["id"] for one in log))'; }
titles() { read_data 'print("\n".join(one["level"] + " " + one["title"] for one in log))'; }
waiting() { read_data 'print("\n".join(sorted(one["code"] for one in open_now.values() if not one["reviewed"])))'; }

# El último día de los datos pasa a ser ayer, y lo demás pasó los mismos días antes.
test_days_keep_their_distance() {
  used_mac
  days() {
    cat "$1/events.jsonl" "$1/status.json" | "$PYTHON" -I -B -c 'import re, sys
from datetime import date
days = [date.fromisoformat(one) for one in re.findall("\"ts\": \"(.{10})T", sys.stdin.read())]
print((date.today() - max(days)).days, *((max(days) - day).days for day in days))'
  }
  local now=$(days "$DATA") before=$(days "$REPO/tests/left_by_1_1_0/data")
  same "$now" "1 ${before#* }"
}

test_the_next_check_says_nothing_new() {
  used_mac
  local before=$(opened) old=$(log_ids)
  local count=${#${(f)old}}
  protect
  full_check
  same "$(titles | tail -n +$(( count + 1 )))" \
    'aviso Ya no se avisa, porque lo aceptaste: Tienes yarn, que todavía no está protegido'
  same "$(log_ids | head -n $count)" "$old"
  same "$(opened)" "$(grep -v ' yarn_uncovered$' <<< "$before")"
  same "$(waiting)" $'campaign_file\ncustom_trust_cert\nnpm_wait_canceled\nrc_changed'
  full_check
  same ${#${(f)"$(log_ids)"}} $(( count + 1 ))
}

# Entre dos pasos de la actualización, la vigilancia nueva puede mirar antes de que esté protegido yarn. Aquí nadie lo aceptó.
test_yarn_is_said_only_if_it_is_not_protected() {
  used_mac
  full_check
  [[ $(waiting) == *yarn_age_missing*yarn_scripts_unguarded* ]]
  protect
  full_check
  same "$(waiting)" $'campaign_file\ncustom_trust_cert\nnpm_wait_canceled\nrc_changed'
}

# La persona acepta lo que vio con la 1.1.0, con las huellas de entonces.
test_what_was_waiting_can_be_reviewed() {
  used_mac
  local key digest pairs=$(read_data 'for key, one in open_now.items():
    if one["level"] == "aviso" and not one["reviewed"]: print(key, one["digest"])')
  protect
  full_check
  same ${#${(f)pairs}} 2
  while read -r key digest; do
    guard --accept $key $digest
    exits 0
  done <<< "$pairs"
  same "$(waiting)" $'campaign_file\nrc_changed'
  guard --ack
  exits 0
  full_check
  same "$(waiting)" campaign_file
}

# Lo que la persona revisó con la 1.1.0 se va y vuelve: el certificado, el programa que arranca solo y el DNS.
test_what_was_reviewed_can_go_and_return() {
  used_mac
  protect
  full_check
  mkdir "$T/away"
  mv "$T/certs" ~/Library/LaunchAgents/com.ejemplo.notas.plist "$T/away"
  print 'Wi-Fi|' > "$T/services"
  full_check
  [[ $(opened) != *(custom_trust_cert|network_changed|new_launch_item)* ]]
  mv "$T/away/certs" "$T"
  mv "$T/away/com.ejemplo.notas.plist" ~/Library/LaunchAgents
  print 'Wi-Fi|10.0.0.53' > "$T/services"
  full_check
  [[ $(opened) == *custom_trust_cert* && $(opened) == *network_changed* && $(opened) == *new_launch_item* ]]
  same "$(waiting)" $'campaign_file\ncustom_trust_cert\nnpm_wait_canceled\nrc_changed'
}

test_nothing_asks_again_in_a_trusted_project() {
  used_mac
  local name code
  for name in npm pnpm bun; do
    mkdir -p ~/proyectos/tienda-$name
    print '{"name": "tienda", "scripts": {"postinstall": "node preparar.js"}}' > ~/proyectos/tienda-$name/package.json
    print 'console.log("listo")' > ~/proyectos/tienda-$name/preparar.js
  done
  review() {
    code=0
    OUT=$(cd ~/proyectos/tienda-$1 && "$PYTHON" -I -B "$REPO/src/npm-guard/npm-guard.py" $1 --project --go-on-32 -- 2>&1 \
      < /dev/null) || code=$?
    same "$1 $code" "$1 $2"
  }
  for name in npm pnpm bun; do review $name 1; done  # no están en la lista: hace falta una persona
  # Un proyecto es una carpeta: su ruta, su número y cuándo se creó.
  "$PYTHON" -I -B -c 'import json, os, sys
path, home = sys.argv[1], os.path.realpath(sys.argv[2])
document = json.load(open(path))
def here(old, entry):
    new = old.replace("/casa", home)
    info = os.stat(new)
    return new, {**entry, "ino": info.st_ino, "born": int(info.st_birthtime * 1_000_000)}
document["projects"] = dict(here(*item) for item in document["projects"].items())
json.dump(document, open(path, "w"))' "$DATA/projects.json" "$HOME"
  for name in npm pnpm bun; do review $name 32; done
  # Lo que no vio sí se pregunta.
  print 'console.log("otro")' > ~/proyectos/tienda-npm/preparar.js
  review npm 1
}

test_the_files_of_the_person() {
  used_mac
  local left=$REPO/tests/left_by_1_1_0/home name
  protect
  # La lista base quedó vacía: se van los ocho nombres que agregó la 1.1.0, y nada de lo que escribió la persona.
  same "$(<~/.npmrc)" "$(grep -v '^allow-scripts=' "$left/.npmrc")"
  for name in .bunfig.toml .zshrc Library/Preferences/pnpm/config.yaml; do cmp ~/$name "$left/$name"; done
  same "$(<~/.yarnrc.yml)" $'npmMinimalAgeGate: 10080\nenableScripts: false'
  # Al desinstalar sale todo lo que puso la 1.1.0, y queda lo de la persona.
  for name in npm pnpm bun yarn zshrc; do settings remove --home "$HOME" --part $name; done
  same "$(<~/.npmrc)" $'//registry.npmjs.org/:_authToken=npm_inventado\nsave-exact=true\nbefore=2020-01-01'
  same "$(<~/.zshrc)" $'alias ll="ls -l"\nexport EDITOR=vim\nexport X=1'
  for name in .bunfig.toml .yarnrc.yml Library/Preferences/pnpm/config.yaml; do [[ ! -e ~/$name ]]; done
}

# Cada archivo de inicio se compara con la copia que guardó la 1.1.0. Sin ella, saldría como nuevo todo lo que tiene.
test_startup_files_are_compared_with_the_saved_copies() {
  used_mac
  local count=${#${(f)"$(log_ids)"}} file expected=
  for file in .config/alias.zsh .zprofile .zshrc; do
    print 'alias gp="git push"' >> ~/$file
    expected+="cambio Cambió ~/$file: 1 línea nueva y 0 quitadas"$'\n'
  done
  full_check
  same "$(titles | tail -n +$(( count + 1 )) | grep '^cambio' | sort)" "${expected%$'\n'}"
  [[ $(read_data 'print([one["detail"] for one in log])') != *'Falta la copia anterior'* ]]
}

# La lista propia sigue valiendo: se bloquea su dominio y se mira su archivo.
test_own_list_is_still_there() {
  used_mac
  protect
  full_check
  rm "$T/root/etc/hosts"
  print -rl -- '127.0.0.1 localhost' "0.0.0.0 $C2_DOMAINS" ":: $C2_DOMAINS" > "$T/root/etc/hosts"
  print 'alias gp="git push"' >> ~/.config/alias.zsh
  full_check
  [[ $(read_data 'print([one["detail"] for one in log])') == *mi-sitio.example* ]]
  [[ $(titles) == *'Cambió ~/.config/alias.zsh'* ]]
}
