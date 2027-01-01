# Registro de cambios

## 1.12.2 — 2027-01-01

### Qué cambia para ti

Si acabas de instalar Apple container, el primer análisis podía fallar, porque le falta su kernel de Linux y nadie contestaba si se descargaba. Ahora mac-code-guard avisa y pide que se descargue, una sola vez. Son cerca de 700 MB, y con una conexión lenta puede tardar más de una hora. Si ya analizaste un repositorio, lo tienes y no se descarga nada.
Además, al desinstalar mac-code-guard ahora se borra la imagen del sandbox, que ocupaba cerca de 1 GB. Apple container y Colima se quedan, porque los puede usar otro programa.

### Detalles técnicos

- `container system start` pregunta si instala el kernel cuando falta. Sin una entrada sale con 1 y deja el servicio encendido, así que parecía listo. Ahora `CLI.install_kernel` lo corre antes de armar la imagen y, si no sale con 0, repite con `--enable-kernel-install` y hasta 2 horas de límite. Con el kernel puesto no descarga nada.
- La ventana espera hasta 3 horas al preparar, instalar o analizar, para que alcance esa descarga.
- `uninstall.zsh` corre el nuevo `repos/sandbox_remove.py`, que borra solo las imágenes del guard en Apple container, y quita `~/Library/Caches/mac-code-guard-sandbox`, la copia que se usa con Colima. Un servicio apagado se enciende para mirar y se deja apagado. Si algo falla, lo dice con «Nota:» y sigue desinstalando.

## 1.12.1 — 2027-01-01

### Qué cambia para ti

Después de reiniciar la Mac, Apple container queda apagado, y la ventana decía «Falta generar la imagen del sandbox» aunque la imagen estuviera ahí. Ahora dice que está apagado y se enciende solo cuando analizas un repositorio. También lo puedes encender tú, en «Ajustes › Sandbox».
Además, el sandbox seguía usando el código con el que se armó su imagen la primera vez, aunque actualizaras. Ahora la imagen se arma otra vez cuando una versión nueva cambia lo que va dentro, y la anterior se borra. Por eso tu próximo análisis va a tardar unos minutos más, una sola vez. La imagen nueva ocupa unos 300 MB menos en el disco.
Si no analizas repositorios, no cambia nada para ti.

### Detalles técnicos

- `apple_container.py` pregunta por el servicio con `container system status` antes de buscar la imagen, y `prepare` lo enciende si hace falta. Antes, cualquier error de `container image inspect` contaba como que la imagen no estaba, y se armaba otra vez. `sandbox_info.py state` dice `running` en cada motor, y mirar el estado no enciende nada.
- La etiqueta de la imagen ya no es `1.1.0` fija: son 12 caracteres de una huella SHA-256 de la receta y de los archivos de `GUEST_FILES`, que son los únicos del guard que se copian a la imagen, junto con las listas de dominios. Las listas no cuentan para la huella. Una prueba compara `GUEST_FILES` con lo que importan los programas que corren dentro.
- Cuando la imagen nueva queda lista se borran las anteriores del guard, en Apple container y en la copia privada de Colima. Si no se pudo armar, la anterior se queda.
- El Python de la imagen se compila sin sus propias pruebas ni la librería estática: de 395 a 307 MB comprimida.
- «Repositorios» y «Ajustes › Sandbox» comparten el mismo texto, y ya no muestran la etiqueta.

## 1.12.0 — 2026-12-31

### Qué cambia para ti

Desde esta versión, «Instalar…» abre la Terminal y ahí se instala la versión nueva. Así puedes usar tu huella, si la tienes activada para la Terminal, en vez de escribir siempre la contraseña. Verás cada paso y cómo quedó. Esta vez todavía sale el cuadro de antes, que solo acepta la contraseña: el cambio se nota en la siguiente. Si no eres administrador de la Mac, todo sigue igual.
Además, instalar mac-code-guard en otra Mac ahora es un solo comando, que está en la página del repositorio.
Y si desinstalas dejando las protecciones de npm, pnpm, bun y yarn, y después vuelves a instalar, ya las puedes quitar al desinstalar otra vez. Antes se quedaban, aunque pidieras quitarlas.

### Detalles técnicos

- `install.zsh`, en la raíz, corre en orden los programas de `install/` y se detiene en cuanto uno falla. Antes de la contraseña comprueba que el clon venga de este repositorio y busca malware conocido: con una alerta no sigue, y tampoco si el ícono está rojo y no se sabe por qué. Una instalación nueva no confirma nada por la persona: abre la ventana, donde se termina. Si ya está instalado, actualiza desde el clon.
- `install/update.command` usa `update_install.py prepare` y `finish`, como la ventana, con `sudo -k` en medio. Mira si hay una alerta antes de empezar y justo antes de la contraseña; si la vigilancia está detenida, primero busca malware conocido. Cuando ya empezó a instalar, ni Ctrl+C ni cerrar la ventana hacen que diga algo falso sobre cómo quedó. La app solo lo abre con la Terminal de Apple; si no se abre, muestra el comando. Quien no es administrador sigue con el cuadro de macOS, donde otra persona puede poner su contraseña.
- La app abre su ventana cuando encuentra `request-show-window` en la carpeta de datos, y lo borra. Si no se puede borrar, lo atiende una sola vez.
- `install/verify.zsh --not-finished` comprueba una instalación a la que solo le falta que la persona la termine. `updates.py newest` dice qué versión se puede instalar. `--finish-install` ya no manda a «Ver qué falta…» cuando hay línea base, porque esa línea del menú solo sale la primera vez.
- `uninstall.zsh --keep-protections` conserva `protections.json`, que dice qué puso mac-code-guard y qué había antes. Si no está, al quitar las protecciones se dice cuáles se quedan, en vez de «no había nada que quitar».
- Las guías y `check-prereqs.zsh` dicen `git switch main` antes de `git pull`: «Instalar…» deja el clon en la etiqueta de la versión.

## 1.11.0 — 2026-12-31

### Qué cambia para ti

Si al instalar el candado se queda naranja, ahora te dice qué falta. Haz clic en él y elige «Ver qué falta…»: verás cuántos avisos tienes que confirmar y, cuando no quede ninguno, un botón para terminar la instalación. Antes solo decía que volvieras a la guía, y había que terminar en la Terminal.
Si tu candado no está naranja, no tienes que hacer nada: tu instalación ya está completa.

### Detalles técnicos

- «Estado» separa lo que falta: avisos por confirmar, algo que no se pudo revisar, o solo pulsar «Terminar la instalación». El botón sale también en «Registro», donde se marca el último aviso, y corre `mac-code-guard --finish-install`, que revisa todo otra vez y decide. La app no da nada por confirmado.
- `events.py baseline-saved` recalcula el estado: el ícono dice «Todo limpio» en cuanto se guarda la línea base, sin esperar a la siguiente revisión.
- `install/start.zsh` dice que falta terminar. `install/verify.zsh` ya no termina con «Todo está instalado y funcionando» sin la línea base: sale con 1, y con `--bar-will-restart` solo lo anota, porque actualizar no falló por eso.

## 1.10.0 — 2026-12-31

### Qué cambia para ti

Ya puedes desinstalar mac-code-guard sin copiar comandos. El botón «Desinstalar…» está al final de «Ajustes › General», y el menú del ícono te lleva hasta él. Se abre la Terminal, eliges si dejas las protecciones de npm, pnpm, bun y yarn, y ahí mismo se termina. macOS te pide la contraseña, o la huella si la tienes activada para la Terminal. Si hay una alerta sin resolver, el botón no desinstala, porque se borraría el registro de lo que pasó.
Además, la revisión antes de clonar reconoce dos dominios nuevos de quien publicó malware en npm.

### Detalles técnicos

- La ventana confirma y abre `install/uninstall.command` con la Terminal de Apple; si no se abre, muestra el comando para copiarlo. La app con firma ad hoc solo puede pedir la contraseña, y `sudo` en la Terminal acepta la huella. El botón usa la misma condición que instalar una versión nueva: sin alertas sin resolver.
- `install/uninstall.zsh` ofrece correr el paso de administrador en la misma ventana. Sin Terminal, sin ser administrador, si algo falló antes o si la copia instalada está dañada, muestra el comando como hasta ahora. Con Ctrl+C a la mitad dice que la vigilancia puede estar apagada y cómo seguir.
- Lo instalado ya no hace caso a `MACGUARD_TEST_ROOT`: otro programa de la misma persona podía dejarla en la Terminal y cambiar qué `sudo` se usa.
- `known.txt` suma `heleket-invoice-archive[.]net` y `trenchalyzer[.]com`, de los reportes de OSV hasta el 31 de diciembre de 2026.
- El Action diario de las listas corre en Ubuntu 24.04, la última con Python 3.9, y ya termina.
- `tests/all.zsh` compila la app una sola vez y la comparte entre las partes de `test_bar.zsh`.

## 1.9.0 — 2026-12-31

### Qué cambia para ti

Ahora puedes apagar npm-guard cuando quieras desde «Ajustes › General», o desde la Terminal con mcg npm-guard disable, y volver a encenderlo con mcg npm-guard enable. Viene encendido de fábrica. Mientras está apagado, la Terminal deja de revisar paquetes y proyectos antes de instalar, y yarn 1 deja de esperar versiones y de filtrar: puede ejecutar los scripts de todos los paquetes. No cambian los ajustes propios de npm, pnpm, bun ni yarn, ni la vigilancia de tu Mac. En «Estado», la fila de npm-guard dice «Apagado».

### Detalles técnicos

- `src/lib/npm_guard_state.py` guarda la preferencia por usuario en `npm-guard-state`, dentro de la carpeta de datos. Solo `off` con su salto de línea, en un archivo normal, la apaga; si falta, está dañado, es un enlace o no se puede leer, se mantiene la revisión. Se instala con los demás programas de `src/lib`.
- `npm-guard.zsh` consulta la preferencia una vez al empezar cada orden. Apagado, delega en `_npm_guard_call`: sin revisar, sin variables añadidas, sin filtro de yarn 1 y sin `yarn_scripts.py`. Una instalación en curso conserva la decisión con la que empezó. `enable`, `disable`, `estado` y `status` se agregan a `_npm_guard_order`, y `estado` distingue la preferencia de `NPM_GUARD=off`.
- La ventana suma las órdenes `npmGuardState` y `setNpmGuard`, un interruptor con confirmación en «Ajustes › General» que avisa del filtro y de los scripts de yarn 1, la lectura al arrancar, al abrir la ventana y cada 3 segundos mientras está abierta, y la fila «Apagado» en «Estado» sin ocultar los avisos de configuración.
- Documentación y pruebas actualizadas, con hogares simulados.

## 1.8.0 — 2026-12-30

### Qué cambia para ti

Antes de clonar, verás preguntas más breves y una barra que indica en qué etapa va el análisis. El aviso de privacidad aparece una sola vez.
El informe de la Terminal usa colores y tablas para distinguir la gravedad de los avisos y mostrar qué se revisó. También puedes ver los archivos y comandos de los hooks de Git y las fechas de las versiones recientes.

### Detalles técnicos

- La CLI adapta las tablas al ancho de la Terminal y muestra los nombres completos de los paquetes en `--verbose`. El historial y `--json` conservan el formato de texto de la versión 1, sin colores.
- El progreso usa el ancho de la salida de errores y termina la línea al cancelar, al fallar o antes de pedir consentimiento. La salida redirigida no recibe controles de cursor.
- El comando de la Terminal conserva la preferencia `NO_COLOR` y evita repetir los avisos ya mostrados al clonar. No cambian las reglas de análisis ni las confirmaciones.

## 1.7.1 — 2026-12-30

### Qué cambia para ti

Corrige la actualización desde la ventana: la comprobación corría antes de reiniciar el ícono y marcaba que seguía la versión anterior, así que la actualización fallaba y el reinicio no llegaba a hacerse. El ícono vuelve a cargarse con la versión nueva.

### Detalles técnicos

- `install/verify.zsh` acepta `--bar-will-restart`: durante la actualización el ícono anterior sigue abierto y se reinicia al terminar, así que esa comprobación no lo marca como roto; los otros agentes se siguen comprobando. `update_install.py finish` lo usa y después lanza `restart-bar.zsh`, que antes no se alcanzaba a ejecutar.
- Pruebas actualizadas.

## 1.7.0 — 2026-12-30

### Qué cambia para ti

Ahora se pregunta si quieres revisar el código de todos los paquetes antes de analizar un repositorio. Por defecto no se revisa: el análisis consulta OSV, las fechas de publicación y el código del proyecto, y es mucho más rápido. Si dices que sí (o usas la opción --review-package-code), revisa también el código de cada paquete buscando dominios y el informe lo dice. Cuando no se revisa, aparece como comprobación omitida y no cambia la conclusión por sí solo.
Corrige los análisis que pedían instalar las dependencias: un plazo agotado o un fallo puntual de red durante la revisión ya no cierra todo el tráfico del sandbox ni impide la instalación pedida. La revisión de paquetes tiene hasta 20 minutos, y el informe dice el motivo real cuando un paso no se puede abrir.
El informe de la Terminal y de la ventana tiene una estructura nueva: la decisión primero, las vulnerabilidades agrupadas por paquete y gravedad, los indicadores por categoría y la cobertura en una sola tabla. La Terminal suma --summary (predeterminado), --quiet, --verbose, --full, --json, --severity, --no-color y --no-icons, y el avance muestra las seis etapas con su icono y una frase. La ventana presenta el resultado con la misma estructura y suma la sección «Información» en el menú, con la licencia MIT a nombre de su autor y los proyectos que usa, con sus direcciones.

### Detalles técnicos

- `advisories.collect` y `advisories.assess` aceptan `code: bool = True`; con `False` no descargan ni revisan el código de los paquetes, no marcan dominios de paquetes como faltantes y no generan `package_unread`.
- `analysis.Request` agrega `package_code=False`; `Session.collect(..., code=True)` lo pasa al invitado; con `False` se agrega una sola vez el hallazgo de información `package_code_omitted`. `analyze.py`, `mac-code-guard.zsh` y `clone-guard.zsh` aceptan el flag `--review-package-code` y preguntan en la Terminal después de instalar, con `[s/N]` por defecto. La ventana agrega la casilla y `Order.analyzeRepo` lleva el tercer valor.
- `proxy.Gateway` cierra solo la fase activa al vencer su plazo o recibir un error esperable de red, sin revocar el gateway; conserva la revocación para cancelación, desbordes, fallas del contrato y limpieza. Expone `refusal` y queda con una sola definición con candado de cada método.
- `analysis.py` fija plazos separados: descarga y lectura 5 minutos (`READ_SECONDS`), paquetes 20 minutos (`PACKAGES_SECONDS`, también la revisión de lo añadido) e instalación 10 minutos (`INSTALL_SECONDS`); traduce el rechazo de `Gateway.open` a motivos claros por paso.
- `egress.py` distingue una resolución vacía o con error del sistema con `Unresolved`.
- `presentation.py` arma el modelo estructurado del informe (vulnerabilidades agrupadas, indicadores, cobertura), lo
  dibuja en `--summary`, `--quiet`, `--verbose`, `--full` y en el JSON con `schema_version: 1`, y comparte esa estructura
  con la ventana. `protocol.py` lleva las vulnerabilidades estructuradas y la cobertura detallada en `Report`;
  `advisories.py` y `analysis.py` las completan; `analyze.py` y `mac-code-guard.zsh` aceptan los modos y opciones nuevos.
- `Repositories.swift` y `RepositoriesView.swift` leen el informe estructurado (con respaldo para el historial anterior) y
  muestran vulnerabilidades, indicadores y cobertura con la misma organización que la CLI. `InformationView.swift` agrega
  la sección «Información» con la licencia MIT a nombre de su autor y los proyectos usados, con sus enlaces.
- Documentos y pruebas actualizados.

## 1.6.1 — 2026-12-30

### Qué cambia para ti

Corrige el reinicio de la app después de actualizar: ahora lo hace la propia actualización después de verificar la versión nueva, así que el ícono no se queda con la versión anterior aunque la app que actualiza sea una más vieja.

### Detalles técnicos

- update_install.py finish lanza restart-bar.zsh desacoplado tras verify, con 2 segundos de espera; usa bootout y bootstrap. MainWindow ya no reinicia por su cuenta y se quitaron spawnDetached y restartBarWords.
## 1.6.0 — 2026-12-30

### Qué cambia para ti

Instalar y usar mac-code-guard ya no pide el permiso de Acceso total al disco: la instalación y la comprobación terminan sin él, y la vigilancia revisa toda la Mac menos los navegadores. El permiso solo hace falta para vigilar tu navegador, que ahora es una opción: en la ventana, en «Recomendaciones», tarjeta «Cuida tu navegador», enciende «Vigilar tu navegador». Apagada no se lee ningún navegador; encendida sin el permiso, ahí mismo sale el paso a paso para darlo, con un botón que abre Ajustes y otro para volver a comprobar. Con el permiso dado, la primera vez guarda la línea base de los navegadores y lo que ya había no sale como nuevo. Apagarla no borra lo que se encontró de tus navegadores.
En «Estado», la fila «Acceso total al disco» se reemplaza por «Vigilar tu navegador», que dice si está activa, apagada o si falta el permiso, sin cambiar el ícono. Al lado de «Recomendaciones», un número amarillo cuenta lo que queda por resolver: LuLu y «Vigilar tu navegador».
Corrige la imagen del sandbox: su etiqueta ya no cambia con las listas de dominios, y «Ajustes › Sandbox» muestra el motor que se usa y dice cuándo la imagen del sandbox se está generando. También corrige el reinicio del ícono después de una actualización: ahora vuelve a cargarse con la versión nueva.

### Detalles técnicos

- `src/lib/browser_watch.py` lee y escribe la opción `browser-watch` (`on`/`off`) en la carpeta de datos, con `state`, `enable` y `disable`; `install-root.zsh` lo agrega a los archivos obligatorios. `checks.zsh` lee la opción en cada vuelta: apagada, o sin el permiso, no corre las secciones 5, 6, 7 y 12 ni la parte de navegadores de la 2, y la línea base no guarda nada de navegadores.
- `mac-code-guard.zsh` guarda la parte de navegadores de la línea base una sola vez, la primera vez que la opción está encendida y con el permiso, sin tocar el resto. `install/start.zsh` ya no sale con 3 por falta del permiso: `choose_browser_watch` guarda `on` si la vigilancia ya lo tenía y `off` si no, solo la primera vez. `verify.zsh` y `start.zsh` lo dicen como `Nota:`, con los textos de `install/shared.zsh`.
- `events.py` y `report.py` aceptan `--browser-watch on|off`: apagada, las secciones de navegador no cuentan como no revisadas ni bloqueadas y el aviso `blocked` de permiso deja de contar; lo que se encontró de verdad sigue abierto. `--check` no sale 5 por los navegadores apagados.
- `Commands.swift` y `Monitor.swift` leen y cambian la opción; `RecommendationsView.swift` muestra la casilla, el paso a paso y los botones; `Recommendations.swift` tiene los textos y el contador de pendientes; `Sections.swift` lo muestra en la sección; `Overview.swift` reemplaza la fila de Acceso total al disco por «Vigilar tu navegador», que no es urgente ni cambia el estado; `SettingsView.swift` usa la misma fila.
- `apple_container.py`, `colima.py` y `sandbox_info.py` usan la etiqueta fija `mac-code-guard-sandbox:1.1.0`, sin la huella de las listas; `prepare` dice el motor y cómo avanza, y `analyze.py` dice qué motor usa.
- `src/restart-bar.zsh` vuelve a cargar el ícono con `bootout` y `bootstrap`; `MainWindow.swift` lo usa en lugar de `launchctl kickstart -k`.
- Documentos, página y pruebas actualizados.

## 1.5.1 — 2026-12-30

### Qué cambia para ti

Corrige la instalación desde la ventana: después de instalar la 1.5.0, la app no terminaba de poner las protecciones y mostraba un error con «src/npm-guard/npm-guard.zsh». Ahora la actualización termina bien.

### Detalles técnicos

- install/setup-user.zsh busca npm-guard y wait_days.py en src/ cuando corre desde el repositorio, y en la raíz cuando corre instalado.
## 1.5.0 — 2026-12-29

### Qué cambia para ti

Las listas de dominios ahora se actualizan sin esperar una versión nueva. En «Protecciones › Listas» ves las cinco listas, la fecha de la última actualización, un buscador de dominios y los botones «Actualizar ahora» y «Actualizar»; macOS pide la contraseña solo al aplicar. En «Estado» hay una fila nueva con las listas de dominios y otra que dice si la pregunta antes de clonar está activa.
La lista base de scripts de instalación permitidos queda vacía: una instalación nueva no deja correr los scripts de ningún paquete por su nombre. Eliges cada paquete en «Protecciones › Listas», en «Scripts de instalación permitidos», o con mcg npm-guard permitir sharp. Al actualizar se quitan de tu lista solo los ocho nombres que había agregado mac-code-guard; los que agregaste tú quedan.
La sección antes llamada «Qué vigila» ahora es «Protecciones».

### Detalles técnicos

- `.github/workflows/lists.yml` corre una vez al día y a mano: con `tools/update-domains.py` sin `--osv` actualiza `suffixes.txt`, `shared_hosting.txt` y `rdap.txt`, escribe `src/repos/data/lists.json` con `tools/lists-manifest.py` y abre o actualiza un issue con los dominios de OSV sin revisar. `known.txt` y `pass_through.txt` se editan a mano.
- Las listas aplicadas desde la ventana viven en `etc/lists/` y `etc/lists.json`, de root; `install-root.zsh` las conserva al instalar o actualizar y el desinstalador las borra. `lists_store.py` las lee antes que las de `repos/data/` para `domains.py`, `domain_checks.py`, la vigilancia y el sandbox. La etiqueta de la imagen del sandbox lleva la huella de las listas efectivas, así que si cambian se vuelve a armar antes del siguiente análisis.
- `check-update.zsh` lee `lists.json` de `main` después del `git fetch` y guarda `lists-check.json` en la carpeta de datos con `lists_state.py`. `list_update.py` prepara las listas nuevas sin permisos y `apply-lists.zsh` las aplica como root; la contraseña de macOS solo se pide al aplicar y, si se cancela o algo falla, no cambia nada. `lists_info.py` reúne lo que muestra «Protecciones › Listas» y busca un dominio sin salir a internet.
- `BASE_LIST` queda vacía y `user_config.py` quita de `allow-scripts` solo los nombres de `LEGACY_BASE_LIST` que `protections.json` dice que agregó mac-code-guard. `allow_list.py` lee y escribe esa lista en `~/.npmrc` para `mcg npm-guard permitir`/`quitar` y para la ventana. `tools/update-names.py` mantiene la lista `PACKAGES` de `names.py`.
- «Qué vigila» pasa a llamarse «Protecciones», con la parte «Listas» (`ListsView.swift`). «Estado» muestra las filas «Pregunta antes de clonar (clone-guard)» y «Listas de dominios». En «Ajustes › Sandbox», «Motores» tiene el botón «Revisar otra vez».
- Documentos, página y pruebas actualizados.

## 1.4.0 — 2026-12-29

### Qué cambia para ti

npm-guard ahora es un subcomando de mcg: se usa mcg npm-guard estado, mcg npm-guard revisar express, mcg npm-guard permitir sharp y las demás órdenes. Ya no se instala el comando npm-guard suelto, así que hay un solo comando de primer nivel, mac-code-guard o mcg. Las ayudas y los avisos muestran las órdenes con mcg npm-guard.

### Detalles técnicos

- shell.zsh define mac-code-guard y mcg; si el primer argumento es npm-guard, carga npm-guard.zsh si hace falta y llama a _npm_guard_order.
- npm-guard.zsh ya no define la función de primer nivel npm-guard.
- Las ayudas, los avisos y los documentos nombran mcg npm-guard.
## 1.3.1 — 2026-12-29

### Qué cambia para ti

Corrige el aviso de la versión anterior, que mostraba marcas de código en el nombre del comando. mcg hace lo mismo que mac-code-guard y es más corto.

### Detalles técnicos

- Se quitaron los backticks de la sección «Qué cambia para ti» de 1.3.0.
## 1.3.0 — 2026-12-29

### Qué cambia para ti

Ahora mcg hace lo mismo que mac-code-guard y es más corto de escribir. En cualquier Terminal nueva funciona igual que el comando completo.

### Detalles técnicos

- `shell.zsh` define también la función `mcg`, con el mismo entorno limpio y la misma ruta a `mac-code-guard.zsh`.
## 1.2.6 — 2026-12-29

### Qué cambia para ti

Corrige el reinicio de la ventana después de una actualización: ahora el ícono se reinicia con launchd para mostrar enseguida la versión nueva.

### Detalles técnicos

- `MainWindow` usa `launchctl kickstart -k` sobre `dev.maccodeguard.bar` en vez de depender solo de `NSApp.terminate`.
## 1.2.5 — 2026-12-29

### Qué cambia para ti

Ahora en «Ajustes › Sandbox» puedes cambiar de motor con el botón «Usar este»: Apple container o Colima. La elección se guarda y se usa en los próximos análisis y al preparar la imagen. Antes Colima aparecía como «Disponible» pero no había forma de elegirlo.

### Detalles técnicos

- `sandbox_info.py engine appleContainer|colima` guarda la preferencia en `sandbox-engine`; `state` y `prepare` la respetan, y `analyze.py` también elige ese motor primero.
- La fila de cada motor usable que no está en uso tiene el botón «Usar este».
## 1.2.4 — 2026-12-29

### Qué cambia para ti

Corrige el botón «Instalar…» cuando en main hay commits nuevos después de la última etiqueta publicada: ahora instala exactamente la versión de la etiqueta y main puede seguir avanzando sin romper la actualización.

### Detalles técnicos

- `update_install.py` ya no exige estar en main ni mezcla `origin/main`: hace checkout de la etiqueta `vX.Y.Z` publicada y compila esa versión.
## 1.2.3 — 2026-12-29

### Qué cambia para ti

Corrige el error «No hay recursos suficientes para el sandbox» que aparecía al analizar un repositorio desde la Terminal con la opción de instalar dependencias, aunque el sandbox funcionara desde la ventana. Ahora el mensaje dice además cuánta memoria o disco libre falta, y cuánta memoria tiene la Mac.

### Detalles técnicos

- `_memory_mb` usa `/usr/sbin/sysctl` y `/usr/bin/vm_stat`. `mac-code-guard` corre con un entorno sin `PATH` exportado, y `sysctl` no se encontraba: la memoria total quedaba en 0 y la comprobación de instalación fallaba siempre.
- `mac-code-guard.zsh` exporta `PATH` a las carpetas del sistema, y `_resources_problem` explica el motivo con los números reales.
## 1.2.2 — 2026-12-30

### Qué cambia para ti

Corrige el análisis que todavía podía cortarse con «No hay recursos suficientes para el sandbox» cuando la Mac tenía poca memoria libre en ese momento, aunque el sandbox estuviera funcionando bien. Ahora la máquina se sigue limitando a 4 GB y a un cuarto de la memoria de la Mac, pero solo necesita 512 MB libres para arrancar; macOS usa memoria comprimida si hace falta.

### Detalles técnicos

- `apple_container._enough` y `colima._enough` exigen 512 MB libres en vez de la memoria entera de la VM; se mantienen el tope de 4 GB, el cuarto de la memoria total y los 10 GB de disco.
## 1.2.1 — 2026-12-29

### Qué cambia para ti

Corrige un análisis que se cortaba sin empezar cuando se pedía instalar dependencias y la Mac no tenía esos 4 GB libres en ese momento, aunque hubiera funcionado un minuto antes. También quita un aviso repetido sobre la instalación de dependencias al preguntar antes de clonar.

### Detalles técnicos

- El sandbox pide al menos 2 GB de memoria libre para las dos fases; la instalación sigue usando 4 GB como máximo y no pasa de un cuarto de la memoria de la Mac.
- `clone-guard.zsh` ya no imprime el aviso de instalación de dependencias antes de preguntar; lo imprime `analyze.py` una sola vez.
## 1.2.0 — 2026-12-29

### Qué cambia para ti

Cuando hay una versión nueva, ahora aparece en «Estado» y en «Ajustes › Versión» con un botón «Instalar…». Al pulsarlo, mac-code-guard descarga la versión publicada, la compila y te pide la contraseña de tu Mac; al terminar, la ventana se reinicia con la versión nueva. Ya no hace falta un agente para actualizar.
Nunca se instala sola: siempre tienes que pulsar el botón y escribir la contraseña. Si cancelas la contraseña, no cambia nada.

### Detalles técnicos

- `update_install.py` valida el clon, el origen y la etiqueta publicada, compila la versión nueva y termina con `setup-user.zsh`, `start.zsh --no-bar`, `mac-code-guard --finish-install` y `install/verify.zsh`.
- La ventana ejecuta `install-root.zsh` con el cuadro de contraseña de macOS; el mensaje de instalación también dice que se puede usar el botón.

## 1.1.0 — 2026-12-29

### Qué cambia para ti

mac-code-guard ahora analiza la dirección de un repositorio antes de clonarlo. Escribe la dirección en «Repositorios» o usa mac-code-guard --analyze-repo desde la Terminal: se descarga y se lee en una máquina desechable que no ve tus carpetas ni tu red, y te dice si conviene clonarlo. Si lo pides, también instala las dependencias ahí adentro para ver qué harían.
Con Apple container o Colima puedes preparar el sandbox desde «Ajustes › Sandbox». Apple container se descarga y se verifica desde la misma ventana, y la imagen del sandbox se arma sola la primera vez, sin que tengas que volver a prepararla.
En «Ajustes › Sandbox» también puedes hacer que la Terminal y tus agentes de programación pregunten antes de un git clone de un dueño desconocido, y guardar los dueños en los que confías. La pregunta antes de clonar se enciende o se apaga desde la Terminal con mac-code-guard clone-guard enable, disable o status.

### Detalles técnicos

- Motor Apple container para el sandbox: una microVM por análisis, red interna propia, cortafuegos nft dentro de la VM y comprobación de las doce señales de aislamiento antes de descargar. Si Apple container no está o no se puede usar, se usa Colima 0.10.3 o posterior con un perfil privado y el runtime containerd.
- La imagen del sandbox se arma desde la receta fijada del guard (Debian bookworm-slim, Python, Node, npm, pnpm, yarn, bun, osv-scanner y strace), con OSV y fechas de publicación consultadas dentro de la VM y lectura del código de cada paquete; se guarda una copia privada para Colima y se carga en cada perfil nuevo.
- Análisis completo: descarga del commit fijado, lectura del repositorio, inventario de paquetes, OSV, fechas, código de paquetes y, si se pide, instalación vigilada con observador fuera del alcance del proyecto. Se borra la máquina y sus datos al terminar.
- Lo que corre al instalar se comprueba en la instalación vigilada: con el observador completo y sin alertas ni avisos, pasa a «Se ejecuta solo» y no cambia la conclusión; sin instalar, queda en «Revisa antes» con la indicación de analizarlo con instalación. Los archivos comprimidos o binarios que nada del repositorio abre ni nombra se muestran como «Sin revisar» sin cambiar la conclusión.
- `mac-code-guard --analyze-repo URL [--install] [--json]`, historial de los últimos 50 informes y conclusión con los códigos de salida 0, 1, 2, 3 y 130.
- Ventana: sección «Repositorios», ajustes del sandbox, motores, preparación de la imagen, pregunta antes de clonar, dueños en los que confías y avisos para Claude Code, Codex, OpenCode, Copilot, Gemini y Pi.
- `git clone` y `gh repo clone` preguntan en la Terminal antes de bajar un dueño desconocido; los dueños de confianza se guardan en la carpeta de datos. Los avisos de los agentes se agregan a su configuración con copia previa en `respaldos/` y se quitan al desinstalar.
- Instalador de Apple container 1.8.0 descargado desde GitHub, comprobado por SHA-256 y por la firma de Apple; se abre con `open -W` y luego se prepara la imagen.
- Textos y documentos del sandbox, la pregunta al clonar y los avisos de los agentes. La conclusión con alertas se muestra como «No lo clones (recomendación)».
- Las versiones nuevas se anuncian por la última etiqueta `vX.Y.Z` publicada: subir cambios a `main` sin etiqueta no avisa, y el archivo `VERSION` de la etiqueta tiene que coincidir con su nombre.

## 1.0.0 — 2026-12-28

### Qué cambia para ti

mac-code-guard vigila tu Mac y te avisa si aparece algo del malware que llega en ofertas de trabajo falsas. Un ícono en la barra de menú te dice de un vistazo si todo está limpio; desde ahí abres una sola ventana con todo: el estado, el registro, lo que se vigila, las recomendaciones y los ajustes.
npm-guard protege lo que instalas con npm, pnpm, bun y yarn: espera unos días antes de dejar entrar una versión recién publicada, y te dice si un paquete trae malware conocido. Con yarn 1, en una Terminal con npm-guard solo corren los scripts de instalación de los paquetes permitidos, como esbuild, sharp y prisma. Si otro paquete necesita el suyo, npm-guard te dice cuál y cómo permitirlo al terminar la instalación.
Puedes elegir cuántos días esperar (1, 3, 7, 14 o 30) en «Ajustes». En «Recomendaciones» ves cómo está cada navegador y LuLu, un cortafuegos gratuito de otro proyecto. En «Qué vigila» están los proyectos en que confías, y puedes quitar uno.
Después de instalar, cierra las Terminales que tenías abiertas: en ellas yarn no se revisa. Algunos proyectos en que ya confiabas van a preguntar una vez más.

### Detalles técnicos

- Vigilancia cada 10 segundos de conexiones, procesos y archivos de inicio de la Terminal, y cada 5 minutos de todo lo demás: arranque automático, extensiones y perfiles del navegador, tareas de VS Code, proxy, DNS y certificados.
- App lanzadora con Acceso total al disco, y app del ícono con avisos, registro y la lista de lo que se vigila.
- Bloqueo en `/etc/hosts` de los dominios conocidos, y lista propia de dominios y archivos.
- Protección de npm, pnpm, bun y yarn contra paquetes recién publicados y malware conocido.
- Revisión de los paquetes que se nombran, y de cada proyecto la primera vez que se instala: qué código corre, qué protecciones cambia y si trae malware conocido.
- Una ventana con cinco secciones: Estado, Registro, Qué vigila, Recomendaciones y Ajustes. La abren el ícono y las notificaciones.
- Junto a la versión se ve de qué commit salió, para compararlo con el del repositorio.
- npm-guard se pone delante de `yarn` y `yarnpkg`, y de los gestores que corre `corepack`. Con yarn 1 hace que yarn instale sin correr scripts, y después corre él los de los paquetes permitidos.
- Con malware conocido se muestran los paquetes con lo que cuenta su reporte de OSV y dónde leerlo.
- `status.json` dice qué partes no pudo mirar la última revisión, para que «Estado» distinga lo que falta de lo que no se sabe.
- Búsqueda diaria de versiones con `git fetch`, sin permisos especiales.
