# Desarrollo

Cómo cambiar mac-code-guard, probarlo sin instalarlo y publicar una versión. Las decisiones y sus motivos están en
[Diseño](diseno.md).

## Qué hay en cada carpeta

| Carpeta | Qué tiene |
|---|---|
| `src/` | La vigilancia y el comando (`mac-code-guard.zsh`), el cambio de la lista propia (`own-list.zsh`), el de los días de espera (`wait-days.zsh`) y el de las listas de dominios actualizadas (`apply-lists.zsh`), que corren como administrador, la búsqueda de versiones y de listas nuevas (`check-update.zsh`), lo que carga la Terminal (`shell.zsh`) y el que vuelve a cargar el ícono después de una actualización (`restart-bar.zsh`) |
| `src/lib/` | Las 13 secciones (`checks.zsh`), los indicadores (`indicators.zsh`) y los programas de Python que leen navegadores, archivos y tareas, llaman a los puertos de acceso remoto y guardan el registro. `browsers.py` deja además en `browsers.json` cómo quedó cada navegador, para la ventana. `wait_days.py` lee y guarda los días de espera que eligió la persona. `config_readers.py` lee los archivos de npm, pnpm, bun y yarn (`.yarnrc` y `.yarnrc.yml`) para la instalación, la vigilancia (`protections.py`) y npm-guard. `lists_store.py` valida las cinco listas de dominios y dice cuáles valen en esta Mac; `list_update.py` prepara las nuevas sin permisos y las aplica como administrador; `lists_state.py` guarda cuándo se buscaron listas nuevas y cuáles hay; `lists_info.py` reúne lo que muestra «Protecciones › Listas», busca un dominio y lee los scripts de instalación permitidos. `browser_watch.py` lee y guarda si se vigila tu navegador |
| `src/npm-guard/` | La revisión de paquetes y de proyectos. `in_force.py` dice qué configuración vale en la carpeta donde se instala; `workspaces.py`, qué carpeta es la del proyecto; `yarn_run.py`, qué yarn corre ahí y qué archivos lee; `yarn.py`, qué configuración vale con ese, y si el de la versión 1 puede esperar; `yarn_order.py`, qué hace una orden de yarn; `yarn_plan.py`, qué hay que revisar de ella y cómo corre después; `yarn_brings.py`, qué código le da un proyecto a yarn; `yarn_own.py` es un programa aparte, que corre antes de las que no instalan nada, como `yarn dev`, y carga lo mínimo; `yarn_after.py`, otro, que corre después de las que instalan y recuerda lo que cambió el propio yarn; `yarn_scripts.py`, el que corre los scripts que yarn 1 deja sin correr: los de los paquetes permitidos, después de comprobar que lo instalado es lo publicado; `yarn_installed.py` mira qué paquetes quedaron en node_modules, y `yarn_published.py` descarga y compara lo publicado; `yarn_project.py`, los scripts del propio proyecto, y lo que se dice al final; `filter.py`, el registro en 127.0.0.1 que hay entre yarn 1 y el público mientras instala, y que esconde las versiones muy nuevas; `options.py`, qué opciones cambian algo que importe; `lockfiles.py` lee la lista de paquetes, y `yaml_text.py`, un YAML; `specs.py` entiende lo que pide un package.json; `asked.py` dice qué se pide y no está en la lista; `answers.py` entiende y guarda lo que contesta el registro de los paquetes con permiso; `names.py` tiene escrito lo que pidieron alguna vez los paquetes de `PACKAGES`, en `tools/update-names.py`; `allow_list.py` lee y escribe la lista de paquetes permitidos para scripts en el `.npmrc` de la persona, igual para npm-guard y la ventana; `script_words.py` lee el texto de un script, y a qué carpetas y archivos lleva; `seals.py` pone a cada cosa que se cuenta de un proyecto un sello, que cambia si ella cambia; `trusted.py` recuerda en cuáles confía la persona, y `project.py` dice qué corre y qué cambia el proyecto. La red y las preguntas están solo en `npm-guard.py`, menos lo que piden `filter.py` y `yarn_project.py` |
| `src/repos/` | La lectura de un repositorio antes de clonarlo, sin correr nada de lo que trae. `address.py` entiende la dirección que pega la persona. `reader.py` recorre los archivos y dice qué tienen de sospechoso: con `autorun.py`, lo que corre solo; con `shell.py`, `commands.py`, `flow.py` y `programs.py`, el código que ejecuta lo que descarga; con `dependencies.py`, de dónde viene cada paquete; y con `domains.py`, a qué dominios se conecta. `domain_checks.py` dice qué se sabe de cada dominio, con las listas de `data/`: `lists_store.py` lee primero las actualizadas de `etc/lists/` y, si no están, las de fábrica. `data/lists.json` es el manifiesto de las cinco listas. `findings.py` decide el nivel de cada cosa y la conclusión, y `presentation.py` arma el modelo estructurado del informe y lo dibuja en la Terminal y para la ventana |
| `app/` | Las dos apps y su ícono, `AppIcon.icns`, con el dibujo de donde sale, `AppIcon.svg` |
| `app/launcher/` | La app de la vigilancia, la única que puede tener Acceso total al disco, y solo lo necesita para «Vigilar tu navegador». `parent.plist` es la regla de que solo launchd la inicie |
| `app/bar/` | La app del ícono, la ventana y las notificaciones. Lo que decide qué mostrar no usa la pantalla, y así se prueba: `Model.swift` (lo que se lee), `Overview.swift` (lo que dice «Estado»), `LogRows.swift` (las filas de «Registro»: una por hallazgo, con su historia), `Sections.swift` (las otras secciones y a dónde lleva cada clic), `Recommendations.swift` (qué se recomienda y cuándo se recuerda), `Browsers.swift` (cómo está cada navegador), `Notices.swift` (los avisos y el menú), `Commands.swift` (lo que se le pide a la vigilancia, y lo que corre como administrador), `WatchList.swift` (la lista de dominios y archivos, los proyectos en que confía la persona, y las filas y el buscador de «Listas») y `Monitor.swift` (que junta todo). `MainWindow.swift` es la ventana, `LogTable.swift` la tabla de «Registro», `Ask.swift` las preguntas, `Uninstall.swift` lo que hace «Desinstalar…» antes de abrir la Terminal, y cada sección tiene su archivo, que termina en `View.swift`: `ListsView.swift` es «Protecciones › Listas» |
| `install.zsh` | Lo que corre la persona para instalar: llama en orden a los de `install/` y decide cuándo detenerse |
| `install/` | Los scripts de instalar, actualizar, comprobar y desinstalar |
| `launchd/` | Los tres agentes de arranque |
| `tools/` | Lo que usa quien publica una versión y el Action diario de las listas. No se instala. `lists-manifest.py` escribe el manifiesto de las cinco listas en `src/repos/data/lists.json`; `update-names.py` reescribe `names.py` con los nombres de `PACKAGES` |
| `.github/workflows/` | El Action diario de las listas, `lists.yml`: actualiza las tres públicas, escribe el manifiesto y abre o actualiza el issue de los dominios de OSV |
| `tests/` | Las pruebas |

`src/lib/npm_guard_state.py` comparte la preferencia de npm-guard entre Ajustes y zsh. Solo `off` con su salto de línea
en `npm-guard-state` apaga la intervención automática. Una orden en curso conserva la decisión con la que empezó.

No hay dependencias que instalar: todo usa zsh, el Python 3.9 de Apple, Swift y programas de macOS.

## Las pruebas

Todas, antes de publicar o de proponer un cambio. Tardan unos 13 minutos:

```zsh
caffeinate -i zsh tests/all.zsh
```

Tiene que salir con 0. Si algo falla, dice en qué archivo quedó la salida. `caffeinate -i` evita que la Mac se duerma: si se
duerme a la mitad, algunas pruebas fallan por tiempo.

Solo una parte, mientras trabajas. Con `store` corren todas las que tengan «store» en el nombre del archivo, y con `store.py`,
solo `tests/test_store.py`:

```zsh
zsh tests/run.zsh store
```

**Si solo revisas dominios de OSV,** o sea, `known.txt`, `tools/osv-left-out.txt`, el manifiesto y la fecha en
[Indicadores](indicadores.md), no hace falta la suite completa ni medir falsos positivos. Bastan estas, después del commit,
porque una compara la fecha de cada lista con la de su último commit:

```zsh
zsh tests/run.zsh lists_manifest.py
zsh tests/run.zsh repo_domains.py
zsh tests/run.zsh docs
```

Las pruebas usan una carpeta personal inventada y programas simulados. No tocan tus archivos, no piden la contraseña y no
usan internet.

**Los límites** evitan que una prueba mala bloquee la Mac:

| Variable | Por defecto | Al pasarse |
|---|---|---|
| `MACGUARD_TEST_TIMEOUT` | 600 segundos para cada corrida de `tests/run.zsh` | Sale con 124 |
| `MACGUARD_TEST_MAX_RSS_MB` | 1024 MB para cada proceso, y el doble para el compilador de Swift | Sale con 125 |

`tests/all.zsh` corre hasta 8 partes a la vez, y cada una tiene esos límites. Las pruebas de las dos apps compilan Swift de
verdad, y eso ocupa entre 1.2 y 1.5 GB de memoria. Nunca hay dos compilaciones a la vez.

**Al escribir una prueba:**

- Escríbela antes que el cambio, y mírala fallar.
- Usa `setup` o `make_home`, de `tests/lib.zsh`, para tener una Mac simulada. Nunca uses tus archivos de verdad. npm-guard lee
  también los de la carpeta donde corre y los de más arriba: `tests/run.zsh` empieza en una vacía.
- Si mides tiempo, empieza cuando el programa simulado ya está corriendo: con la Mac ocupada tarda segundos en arrancar.
- Los comandos del sistema se reemplazan con `stub` y `script`.
- En zsh escribe `not orden` y no `! orden`: con `!`, la prueba sigue aunque falle.
- No uses archivos ni reserves memoria de más de 64 MB.

## Probar un cambio sin instalar

Una revisión completa con el código del clon. No guarda nada:

```zsh
zsh src/mac-code-guard.zsh --check
```

Con «Vigilar tu navegador» apagada, o sin el permiso en la Terminal, no lee los navegadores. Si termina con 5, es
«incompleta»: dice arriba qué no se pudo revisar.

La app del ícono, con una Mac simulada en la carpeta que elijas:

```zsh
zsh install/build.zsh --test-root /ruta/completa/de/la/carpeta
```

La app de la vigilancia, para que corra otro script en lugar de la vigilancia:

```zsh
zsh install/build.zsh --test-script /ruta/completa/del/script
```

**La app de verdad no se puede correr a mano.** Va firmada para que solo launchd la inicie: si la abres desde una Terminal,
macOS la cierra y deja un informe de error. La de prueba no lleva esa regla.

Quedan en `~/Library/Caches/mac-code-guard-build/test`, con otro identificador, y no reemplazan a las instaladas. Cada vez se
borra lo que había en esa carpeta: solo queda la última que compilaste.

**No corras `install.zsh` ni los demás scripts de `install/` para probar.** Cambian tu Mac de verdad.

## De qué commit salió lo instalado

`install/build.zsh` deja un archivo `COMMIT` al lado de `VERSION`: una línea con las 40 letras del commit del clon. Termina
en `-dirty` si el clon tenía cambios: un archivo que git sigue y ya no es el de ese commit, o uno nuevo en `src/`, `install/`,
`launchd/` o `app/`, también si git lo ignora. Los nuevos que la compilación quita no cuentan: `.DS_Store`, `__pycache__` y
`*.pyc`. `mac-code-guard --version` lo muestra corto: «1.0.0 (3fa9c1d)» o «1.0.0 (3fa9c1d, con cambios)».

- **Si no se sabe, no hay archivo,** y todo se compila y se instala igual. Pasa sin git, si la carpeta no es un repositorio, si
  git falla o tarda más de 30 segundos, y si el clon cambió mientras se compilaba. `--version` dice entonces solo la versión.
- **Tampoco se sabe si git puede no mostrar un cambio:** con un archivo marcado con `skip-worktree` o `assume-unchanged`, con
  `core.worktree`, un filtro o algo de git-lfs en la configuración del clon, con atributos que solo tiene ese clon
  (`.git/info/attributes` o `core.attributesFile`), con un submódulo, o con una carpeta `.git` en lo que se instala.
- **git corre al compilar,** como la persona y con lo que cuida `src/lib/git.zsh`: no sale a la red ni corre un programa que
  diga el clon. El paso de administrador y la vigilancia nunca lo corren.
- **El archivo solo vale con esa forma exacta.** Con otra, `install-root.zsh` no instala, y `--version` no muestra nada de lo
  que diga.
- **Qué prueba:** de qué código del clon se compiló, según el git de la persona. No prueba que nadie lo haya cambiado después,
  ni que ese commit esté publicado. `install/verify.zsh` compara los archivos instalados con los del clon, no el commit.

## Reglas del código

- **La vigilancia puede tener Acceso total al disco, y solo lo usa para «Vigilar tu navegador».** Lee antes
  [las reglas de ese permiso](diseno.md#las-reglas-del-acceso-total-al-disco). La más importante: nada que la persona pueda
  modificar decide qué corre con él. Apagada la opción, o sin el permiso, todo lo demás se revisa igual.
- **El código, los mensajes de commit y el issue que abre el Action de las listas van en inglés.** Los textos que
  ve la persona, los comentarios y los documentos van en español, con tuteo.
- **Todo lo que se lee es un dato.** Los nombres y contenidos de archivos los puede haber escrito un atacante: nunca son una
  orden, un patrón ni una opción.
- **Nunca se muestra un secreto.** Lo que sale de un archivo de la persona pasa antes por `src/lib/redact.py`.
- **Nada personal:** ni rutas de una carpeta personal, ni nombres, ni datos de una empresa. `tests/test_docs.zsh` revisa una
  parte.
- **Si cambias un comando, un código de salida o un texto**, cambia también los documentos que lo mencionan.

**Un indicador nuevo** va en `src/lib/indicators.zsh`, con su fuente en [Indicadores](indicadores.md) y una prueba. En los
documentos, los dominios y las direcciones maliciosos se escriben con corchetes, para que nadie los abra por error.

**Una falsa alarma** se corrige aquí, con una versión nueva, para que se arregle en todas las Macs. Marcar la alerta como
revisada solo la calla en una, y no sirve para terminar una instalación, menos si puede ser de la persona: las que empiezan con
«Si lo hiciste tú» o «Si lo pusiste tú». El detalle de una de esas lleva una huella de todo lo que encontró: si algo cambia,
vuelve a avisar.

**Cambiar `app/launcher/` tiene un costo:** macOS olvida el permiso, y quien vigila su navegador tiene que darlo otra vez.
También pasa si cambias `app/AppIcon.icns` o la versión mínima de macOS en `install/build.zsh`. Dilo en «Qué cambia para ti».

**El ícono de las apps** se hace una vez y se guarda en el repositorio. `sips -s format png` convierte `app/AppIcon.svg`,
`sips -z` saca los lados de 16, 32, 128, 256 y 512 puntos y el doble de cada uno (`icon_16x16.png`, `icon_16x16@2x.png`…), y
`iconutil -c icns` los junta. Los candados de la barra de menú son otros dibujos, escritos en `app/bar/Icon.swift`.

## Lo que corre solo en un repositorio

El lector primero busca peligro y después distingue lo habitual (`Usual` en `src/repos/autorun.py`). Solo se apartan
órdenes de instalación en `package.json` y de git en `.husky/`. Se muestran con el nivel `solo`, sin cambiar la conclusión.
Todo lo que corre al abrir una carpeta sigue dando aviso como mínimo.

La lista es corta: `husky` con o sin `install`, `tsc` con o sin `--noEmit` y `lint-staged` con órdenes conocidas en
`package.json`. Entre esas órdenes se admite también `prettier --write` o `--check` sin configuración del proyecto.
Se exige que la configuración esté en el mismo paquete, o en el de la raíz para los hooks de `.husky/` de la raíz.
Se siguen las llamadas `npm run` al mismo archivo, incluidos los scripts anteriores y posteriores. Cada etapa de instalación
se puede mostrar aparte si se distingue su línea sin dudas y el archivo completo no tiene señales de peligro.
No basta el nombre:
se comprueban también los nombres de archivos y paquetes, el origen de las dependencias y las configuraciones. Si hay
dudas, incluso por un límite de lectura, se conserva el aviso. Por ejemplo, `rollup -c` y `lint-staged.config.js`
pueden ejecutar código del repositorio.

Para ampliar la lista, comprueba en el código de la herramienta qué puede cargar, agrega pruebas de lo admitido y de lo
que debe seguir dando aviso y repite la medida de publicación. Reconocer una orden no prueba que el paquete sea seguro.

## Lo que va dentro de la imagen del sandbox

`GUEST_FILES`, en `src/repos/apple_container.py`, dice qué archivos se copian a la imagen: `reader.py`, `guest/observer.py`,
`guest/installed.py` y lo que importan. De ellos y de la receta sale la etiqueta. Si cambias uno, cada persona arma la imagen
otra vez en su próximo análisis: dilo en «Qué cambia para ti». Si uno empieza a importar otro archivo, agrégalo a la lista. Una
prueba la compara con lo que importan de verdad.

## Comprobar el sandbox antes de entregarlo

El motor del sandbox (Apple container y Colima, en esta entrega) no se habilita sin demostrar su
aislamiento en una máquina aparte. Esas comprobaciones son reales —arrancan la VM, usan la red y tocan la Mac—, así que
**no forman parte de las pruebas unitarias** y **solo se corren con permiso explícito, contigo
presente, para cada bloque**. `tests/test_sandbox_acceptance.py` decide la entrega con una matriz de
datos ficticios y dobles en memoria: sin red, sin motores y sin arrancar nada.

`tools/check-sandbox.py` lee la evidencia: `evaluate(evidence)` devuelve los motivos que impiden
entregar (una lista vacía es «aprobado»; si falta una prueba, no se pudo medir o se saltó el motor,
queda «pendiente»; una salida fuera del proxy es «rechazo» aunque el informe del repositorio salga
bien). Sin autorización explícita no arranca ningún motor: `run_real` se niega si no llega
`authorized=True`.

Las comprobaciones reales, en orden, cada bloque con su propio permiso:

1. **Aislamiento (§8).** En una VM aparte, con destinos de prueba controlados (direcciones reservadas
   para documentación, nunca un dominio hallado), comprobar que solo se llega al proxy y que la Mac y
   la red local no son alcanzables, en IPv4 e IPv6. Antes y después se compara el estado ajeno, sin
   abrir archivos personales. Si algo no se cumple, no se descarga ningún repositorio.
2. **Observador y recuperación.** Probar que el observador registra procesos, archivos y conexiones
   sin que lo instalado lo apague; qué pasa si desaparece; la cancelación en cada fase y la
   recuperación al siguiente inicio. Si falla, no se habilita el motor.
3. **Un proyecto mediano de prueba**, preparado para este fin, con y sin instalación, sin ejecutar
   muestras reales. Verificar los límites, la memoria de la Mac, el rendimiento del proxy y la
   limpieza.

Cada bloque deja sus resultados en la matriz —solo resultados, tiempos, máximos y versiones, nunca
datos personales ni contenido descargado— y `tools/check-sandbox.py` los evalúa. No se cambian las
cuotas para aprobar una corrida, y la publicación sigue bloqueada mientras la parte 1 tenga trabajo
pendiente.

## Publicar una versión

1. Elige el número, `X.Y.Z`: el tercero si solo arregla algo, el segundo si agrega algo, y el primero si la persona tiene que
   hacer algo distinto.
2. En el mismo commit, cambia `VERSION` y agrega la versión arriba de las demás en `CHANGELOG.md`, con esta forma exacta:

   ```text
   ## X.Y.Z — AAAA-MM-DD

   ### Qué cambia para ti

   Dos o tres líneas en lenguaje simple.

   ### Detalles técnicos

   - Lo que cambió en el código.
   ```

3. Escribe otra vez los nombres que piden los paquetes de `PACKAGES`, que son los que la instalación permitía de fábrica,
   y mira qué cambió con `git diff`. Baja unos 14 MB del registro público de npm:

   ```zsh
   /usr/bin/python3 -I -B tools/update-names.py
   ```

   Hazlo también si agregas o quitas uno de esos paquetes en `tools/update-names.py`. Si hay nombres nuevos, van en un
   commit anterior al de la versión.
4. Escribe otra vez las listas de dominios y su manifiesto, y revisa a mano los dominios nuevos que muestra: es lo que dice
   [Indicadores](indicadores.md). Baja unos 230 MB, y lo que cambie va también en un commit anterior:

   ```zsh
   /usr/bin/python3 -I -B tools/update-domains.py --osv
   /usr/bin/python3 -I -B tools/lists-manifest.py
   ```

   El Action diario mantiene las tres listas públicas; `known.txt` y `pass_through.txt` se cambian a mano, y el manifiesto
   va en el mismo commit que las listas.

5. Mide la lectura de repositorios con los proyectos y paquetes populares de `tools/popular.txt`, después de los dos pasos
   anteriores y con el código que vas a publicar. La primera vez baja unos 600 MB y tarda cerca de media hora. Lo que baja queda
   comprimido en la carpeta que nombras, fuera del repositorio, y las siguientes tardan unos 10 minutos.

   ```zsh
   mkdir -p ~/medida-mac-code-guard
   caffeinate -i /usr/bin/python3 -I -B tools/false-positives.py ~/medida-mac-code-guard
   ```

   Tiene que salir con 0. Con «No lo clones» para algo popular no se publica: se corrige la regla para todos, nunca con una
   excepción para un proyecto, porque un atacante la copiaría. Tampoco si más de 15 de los 42 proyectos dan «Revisa antes» por
    algo más que archivos compilados, ilegibles o grandes, submódulos o límites de lectura. Un aviso de algo que corre solo
    sí cuenta para esos 15. Hazlo también si cambias algo de `src/repos/`.
6. Corre todas las pruebas.
7. Instala esa versión en tu propia Mac y comprueba que `zsh install/verify.zsh` termine con 0.
8. Cuando el commit esté en `main`, ponle la etiqueta `vX.Y.Z` y sube las dos cosas.

**«Qué cambia para ti» es el texto del aviso** que ve cada persona. Antes va una frase fija: ese aviso nunca pide pegar un
comando ni escribir una contraseña. Lo tuyo sale debajo, con «>» en cada línea, para que se sepa qué escribió quien publicó la
versión:

- Sin Markdown y sin tabuladores: los asteriscos y los corchetes se verían.
- Hasta unas 3500 letras: el aviso entero tiene 4000. Si alguien se saltó versiones, ve juntas las de todas, y lo que no
  cabe se corta.
- No escribas ahí un comando para pegar: el mismo aviso dice que no se le haga caso.
- Sin él, el aviso dice «Esta versión no trae explicación.»

**Todos la ven pronto.** Cada Mac busca una vez al día la etiqueta `vX.Y.Z` más nueva que haya en el repositorio y lee el
`VERSION` y el `CHANGELOG.md` de ese commit. Subir cambios a `main` sin una etiqueta nueva no avisa a nadie. Por eso el
`VERSION` del commit de la etiqueta tiene que ser exactamente `X.Y.Z`, sin la `v`, y `VERSION` y `CHANGELOG.md` van en el
mismo commit, cuando todo lo demás de la versión ya está en `main`.
