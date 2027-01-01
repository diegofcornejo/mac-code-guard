# Instalar, actualizar o desinstalar sin un agente

Es un comando, y también está [paso a paso](#paso-a-paso). Necesitas macOS 14 o más nueva y la contraseña de un administrador de
la Mac. No hace falta una cuenta de GitHub. Está probado en macOS 27.3 con Apple silicon: en las demás desde la 14 debería funcionar, pero no
está probado.

**Si un paso falla y no lo puedes arreglar,** no sigas. Puede ser una falla de mac-code-guard: cuéntala en
[su repositorio](https://github.com/diegofcornejo/mac-code-guard), sin contraseñas ni llaves.
[Lee esto antes de copiar lo que salió.](como-funciona.md#antes-de-mandarle-el-registro-a-alguien)

- [Instalar](#instalar) con un comando, o [paso a paso](#paso-a-paso)
- [Actualizar](#actualizar)
- [Desinstalar](#desinstalar)

## Instalar

**¿Ya empezaste antes y salió una alerta?** No repitas los pasos. Primero haz lo que dice
[Qué hacer ante una alerta](../README.md#qué-hacer-ante-una-alerta).

Abre la Terminal y pega esto:

```zsh
git clone https://github.com/diegofcornejo/mac-code-guard.git "$HOME/mac-code-guard" && zsh "$HOME/mac-code-guard/install.zsh"
```

Hace los pasos de abajo, en el mismo orden, y dice una línea por cada uno:

1. Mira que la Mac esté lista y que el clon venga de este repositorio. Si sale una línea «Ojo:», la muestra y te pregunta si
   sigue. [Aquí dice qué significa cada una.](#1-comprueba-que-tu-mac-está-lista)
2. Busca malware conocido. **Con una alerta se detiene, aunque la reconozcas,** y no llega a pedir la contraseña. Haz lo que dice
   [Qué hacer ante una alerta](../README.md#qué-hacer-ante-una-alerta). Si es tuya sin ninguna duda, sigue el
   [paso a paso](#paso-a-paso).
3. Compila, muestra la orden de administrador y la corre. Ahí pones tu contraseña, o tu huella si la activaste para `sudo`. Si
   pasan 5 minutos sin ponerla, aprieta Ctrl+C y corre el comando otra vez.
4. Pone las protecciones de npm, pnpm, bun, yarn y la Terminal, enciende la vigilancia y comprueba todo. Si una protección no
   quedó, sale al final, en «Queda pendiente:», con lo que hay que hacer.
5. Abre la ventana de mac-code-guard. **Falta un paso, y es tuyo:** confirma los avisos, si hay, y pulsa «Terminar la
   instalación», como dice el [paso 6](#6-haz-la-revisión-inicial).

Después cierra las Terminales que ya estaban abiertas, porque siguen sin protección, y lee
[Qué hacer ante una alerta](../README.md#qué-hacer-ante-una-alerta), antes de necesitarlo. Acepta también las notificaciones
cuando mac-code-guard las pida.

**¿Se detuvo?** Lo último que dice es si cambió algo. «No se instaló nada» quiere decir que todo sigue como estaba. «Quedó a
medias» quiere decir que la parte de administrador ya está: arregla lo que dice y corre el comando que muestra, que es
`install.zsh` otra vez. Se puede repetir las veces que haga falta. Si la carpeta `mac-code-guard` ya existe, `git clone` no
sigue: si es de este repositorio, entra en ella y corre `git switch main`,
`git pull --ff-only` y `zsh install.zsh`.

**Si no eres administrador,** `install.zsh` no empieza. Sigue con un agente y [su guía](instalacion-con-agente.md).

### Paso a paso

Es lo mismo, con cada parte por separado: sirve para leer cada una antes de correrla, o si `install.zsh` se detuvo. Son siete
pasos, y toma unos 10 minutos.

Abre la Terminal. Si usa otro programa que no sea zsh, como fish o bash, escribe `zsh` y pulsa Enter. Clona el repositorio en
una carpeta que **no** sea Escritorio, Documentos, Descargas ni iCloud Drive: macOS no deja que la búsqueda de versiones
nuevas lea esas carpetas.

```zsh
git clone https://github.com/diegofcornejo/mac-code-guard.git "$HOME/mac-code-guard"
cd "$HOME/mac-code-guard"
```

Corre todos los pasos desde esa carpeta, en orden. Cada script te dice al final si puedes seguir. Si una línea empieza con
«Mal:», haz lo que dice y corre el mismo paso otra vez. Si sale la misma línea dos veces, no sigas.

### 1. Comprueba que tu Mac está lista

```zsh
zsh install/check-prereqs.zsh --clone "$PWD"
```

Tiene que terminar con «Todo listo para instalar.» No cambia nada.

- La línea «Nota: viene de …» tiene que decir `https://github.com/diegofcornejo/mac-code-guard.git` o, si clonaste por SSH,
  `github.com:diegofcornejo/mac-code-guard.git`. Si dice otra, o no sale ninguna, no sigas.
- Si dice «tu usuario no es administrador de esta Mac», sigue con un agente y [su guía](instalacion-con-agente.md): `sudo` no
  te va a servir, y el agente puede abrir un cuadro de macOS donde un administrador escribe su usuario y su contraseña. Esa
  persona tiene que estar contigo hasta terminar el paso 5.
- Si faltan las Command Line Tools de Apple, corre `xcode-select --install`, pulsa «Instalar» y espera a que termine.
- Si una línea «Ojo:» dice que hay archivos cambiados en el clon, mira qué cambió con `git status -uall --ignored` y
  `git diff HEAD`. Los archivos nuevos, y los que git no suele mostrar, solo salen en el primero: abre cada uno, menos
  `.DS_Store` y `__pycache__`, que no se instalan. Sigue solo si tú hiciste cada uno de esos cambios. Si no, averigua
  de dónde salieron. Si no lo logras, trátalo como una alerta.
- Las otras líneas «Ojo:» dicen que tu copia no es la última versión publicada, o que no se pudo saber. Tú decides si sigues.

Antes de escribir tu contraseña, mira si la Mac ya tiene malware, que podría verla. Esto no guarda nada:

```zsh
zsh src/mac-code-guard.zsh --check
```

- **Sale algo que empieza con «ALERTA»:** no sigas, y no escribas tu contraseña. Haz lo que dice
  [Qué hacer ante una alerta](../README.md#qué-hacer-ante-una-alerta). Todavía no hay registro donde marcarla: sigue solo si
  cada una empieza su «Qué hacer» con «Si lo hiciste tú» o «Si lo pusiste tú», fuiste tú o es de tu trabajo, sin ninguna duda,
  y no te lo pidieron en una entrevista, una oferta de trabajo o una página web. Márcalas en el paso 6.
  Si es una falsa alarma, haz lo mismo que en el [paso 6](#6-haz-la-revisión-inicial).
- **No sale ninguna, y la última línea es «Todo limpio.» o empieza con «Resultado:»:** sigue. Los avisos se ven en el paso 6.
  Es normal que la revisión quede incompleta, y no hace falta darle ningún permiso a la Terminal.
- **Sale otra cosa:** a tu copia le falta una parte. Clónala otra vez en una carpeta nueva y vuelve al paso 1.

Esta primera revisión no lee los navegadores, y no hace falta para instalar: eso se enciende aparte en el paso 5, y solo si
quieres.

### 2. Compila

```zsh
zsh install/build.zsh
```

Tarda cerca de un minuto. La última línea empieza con «Listo:».

**Haz el paso 3 enseguida.** Lo compilado queda en una carpeta tuya, y mientras tanto otro programa tuyo podría cambiarlo.
Si pasan más de 5 minutos, corre este paso otra vez.

### 3. Instala, con la contraseña

```zsh
sudo -k /bin/zsh -f "$HOME/Library/Caches/mac-code-guard-build/stage/install/install-root.zsh" "$HOME/Library/Caches/mac-code-guard-build/stage"
```

La contraseña no se ve mientras la escribes. Tiene que salir «Quedó instalada la versión …». Una vez que empieza a cambiar
algo, Ctrl-C, Ctrl-Z o cerrar la Terminal no lo dejan a medias: termina lo que empezó.

- **«No se instaló nada»:** todo sigue como estaba. Lee la línea completa:
  - Si dice «no lo dejó mac-code-guard.», **no corras todavía el comando que trae**, que borra lo que otro programa dejó con
    un nombre de mac-code-guard. Mira primero qué es. Si lo sabes y no lo necesitas, córrelo y vuelve al paso 2. Si no sabes qué
    es, trátalo como una [alerta](../README.md#qué-hacer-ante-una-alerta).
  - Si trae otro comando para arreglarlo, córrelo y vuelve al paso 2. Si es para quitar las Command Line Tools de Apple,
    vuelve al paso 1.
  - Si no trae ningún comando, vuelve al paso 2. Si sale lo mismo otra vez, no sigas.
- **«Vuelve a correr esto.»:** repite los pasos 2 y 3.

### 4. Pon las protecciones de npm, pnpm, bun, yarn y la Terminal

```zsh
zsh install/setup-user.zsh --clone "$PWD"
```

Agrega unas líneas a `~/.npmrc`, `~/Library/Preferences/pnpm/config.yaml`, `~/.bunfig.toml`, `~/.yarnrc.yml` y `~/.zshrc`, y
antes guarda una copia de cada uno. El de yarn lo escribe aunque no tengas yarn. Lee las cinco líneas de «Cómo quedó:». Si
una dice que algo no protege, ahí mismo dice qué hacer: hazlo antes del paso 6. Si dice «falta algo.», arregla lo que dice
el texto de arriba y repite este paso: mientras falte, esa protección no funciona, aunque el paso 6 termine.

La línea de yarn dice lo mismo con cualquier versión de yarn, porque no se le pregunta cuál es: la espera funciona con
yarn 4.10 o más nuevo, y con yarn 1 solo desde una Terminal con npm-guard.
[Aquí dice qué pasa con las demás.](como-funciona.md#yarn)

### 5. Enciende la vigilancia

```zsh
zsh install/start.zsh
```

No pide el permiso de Acceso total al disco: la vigilancia arranca sin él y revisa todo menos tus navegadores. Tiene que
decir «… cargó.» tres veces y después una de estas líneas: «Bien: la vigilancia contesta y tiene el permiso de Acceso total
al disco.», una «Nota:» que dice que ese permiso no hace falta para el resto y que «Vigilar tu navegador» está apagado, o una
«Nota:» que dice que no tiene el permiso, o que no se pudo saber. Esa «Nota:» no es un fallo: si quieres que revise tus
navegadores, lee [Vigilar tu navegador](#vigilar-tu-navegador). Si sale una línea «Mal:», haz lo que dice y corre este paso
otra vez.

La primera vez que corre, este paso deja guardado si se vigila tu navegador: encendido si la vigilancia ya tiene el permiso,
apagado si no lo tiene. Si después lo enciendes o lo apagas en «Recomendaciones», queda así.

Acepta también las notificaciones cuando mac-code-guard las pida: sin ellas solo ves las alertas. macOS avisa además de
que hay programas nuevos en segundo plano. Déjalos encendidos.

#### Vigilar tu navegador

Es opcional: el resto de mac-code-guard funciona sin esto. En la ventana que abre el ícono, en «Recomendaciones», tarjeta
«Cuida tu navegador», enciende «Vigilar tu navegador». Si falta el permiso, ahí mismo sale el paso a paso, con el botón
«Abrir Ajustes…», y el botón «Revisar otra vez» para cuando termines. El permiso se da en Ajustes del Sistema:

1. Busca **MacCodeGuard** en la lista de Acceso total al disco (Full Disk Access), que en otras Mac se llama Acceso completo
   al disco. Si no está, agrégalo con el botón «+»: la app está en
   `/Library/Application Support/MacCodeGuard/MacCodeGuard.app`, y en el cuadro que se abre se llega ahí con ⌘⇧G. Si ya
   estaba, quítalo con «−» y agrégalo otra vez.
2. Actívalo. Si sale una ventana que habla de carpetas (Choose Folders for “MacCodeGuard.app”), toca los botones de esta
   tabla, en este orden. Las versiones anteriores de macOS no la muestran: solo piden la contraseña.

   | Qué se hace | En español | En inglés |
   |---|---|---|
   | Primero, el botón que no es el de las carpetas | **Eludir protecciones del sistema** o **Invalidar protecciones del sistema**. No **Seleccionar carpetas** | **Bypass System Protections**. No **Choose Folders** |
   | Salen tres puntos | **OK** en cada uno | **OK** en cada uno |
   | Al final | **Activar acceso total al disco** o **Activar acceso completo al disco** | **Turn On Full Disk Access** |
   | Pide la contraseña | El botón que confirma | **Modify Settings** |
   | Si aparece | **Salir y volver a abrir** o **Cerrar y volver a abrir** | **Quit & Reopen** |

   Esa ventana es igual para todas las apps que piden este permiso: cuenta lo que el permiso deja hacer, no lo que hace
   mac-code-guard. La vigilancia no mira tus fotos, tus mensajes ni tu correo. No elijas **Choose Folders**: no está
   probado, y una carpeta que falte no se revisaría.
3. Vuelve a «Recomendaciones» y pulsa «Revisar otra vez». Ahí sale una fila por cada navegador que tienes. La primera vez
   que los revisa con el permiso, la vigilancia guarda la parte de navegadores de la línea base, para que lo que ya había no
   salga como nuevo.

Para apagarlo, desmarca la misma casilla: no pide la contraseña y deja de leer tus navegadores.

### 6. Haz la revisión inicial

Haz clic en el ícono de la barra de menú, un candado naranja, y elige «Ver qué falta…». «Estado» te dice qué falta: si hay
avisos, míralos con «Ver» y marca como revisados los que reconozcas. Cuando no quede ninguno, pulsa «Terminar la instalación».
El candado deja de estar naranja y dice «Todo limpio». Sigue con el paso 7.

También se puede en la Terminal. Abre una nueva y corre:

```zsh
mac-code-guard --finish-install
```

Los dos hacen lo mismo y pueden tardar dos minutos. En la Terminal dice una de estas cosas, y lo que hay que hacer vale también si
usaste el botón:

- **«Listo: se guardó la línea base y la vigilancia está activa.»** Sigue con el paso 7.
- **«Falta confirmar avisos: …»** Es normal. Haz clic en el ícono de la barra de menú, un candado, y elige «Abrir
  mac-code-guard…». En «Registro», elige cada aviso y lee qué es.
  [Aquí se explica cada uno.](como-funciona.md#los-avisos-uno-por-uno)
  - Si dice que falta una protección de npm, pnpm, bun, yarn o la Terminal, haz lo que dice «Qué hacer»: casi siempre es
    repetir el paso 4 y lo que digan sus líneas. Si es el bloqueo de dominios, repite los pasos 2, 3 y 5. Si el aviso sigue
    ahí, no sigas.
  - Si lo reconoces, pulsa «Marcar como revisado».
  - Si no lo reconoces, no sigas y no lo borres: averigua de dónde salió. Si no lo logras, trátalo como una alerta. Con un
    CAMBIO que no reconoces, tampoco abras otra Terminal.

  Cuando no quede ninguno, corre el comando otra vez.
- **«Hay una alerta: no sigas instalando…»** Haz lo que dice
  [Qué hacer ante una alerta](../README.md#qué-hacer-ante-una-alerta).
  - Si su «Qué hacer» empieza con «Si lo hiciste tú» o «Si lo pusiste tú», fuiste tú o es de tu trabajo, sin
    ninguna duda, y no te lo pidieron en una entrevista, una oferta de trabajo o una página web, márcala como revisada. Si hay
    varias, mira cada una. Cuando no quede ninguna, conecta la Mac y corre el comando otra vez.
  - Si es una falsa alarma, cuéntala en el repositorio y espera la versión que la corrija. Si estás seguro, puedes conectar la
    Mac otra vez. El ícono sigue en rojo hasta esa versión, o hasta que marques la alerta como revisada. Cuando salga, corre
    `git switch main` y `git pull --ff-only` en la carpeta del clon, lee esta guía otra vez y empieza por el paso 1.
  - Si ya sabes qué fue y está resuelto, el título empieza con «Ya no se ve» en el registro. Márcala como revisada y corre el
    comando otra vez.
- **«No se pudo comprobar: …»** Haz clic en el ícono, elige «Abrir mac-code-guard…» y mira en «Registro» qué faltó y por qué:
  - Si es el permiso de Acceso total al disco, y encendiste «Vigilar tu navegador», el paso a paso para darlo está en
    «Recomendaciones», como en el paso 5. Si no lo encendiste, o es que la vigilancia no terminó una revisión, repite el
    paso 5 y corre el comando otra vez.
  - Si es que la Mac no está en ninguna red, conéctala y corre el comando otra vez.
  - Si es que el acceso remoto no contestó a tiempo, mira qué está encendido en Ajustes → General → Compartir. Si ahí no hay
    nada encendido, cierra el programa que usa el puerto 22, 5900 o 3283. Después, corre el comando otra vez.
  - Si dice que algo no se pudo guardar o escribir, mira que el disco no esté lleno y corre el comando otra vez.
  - Con otro motivo, o si sale otra vez, no sigas.

Si dice que no existe la orden `mac-code-guard`, tu Terminal no usa zsh. Usa esto en su lugar:

```zsh
/bin/zsh -f "/Library/Application Support/MacCodeGuard/mac-code-guard.zsh" --finish-install
```

### 7. Comprueba

```zsh
cd "$HOME/mac-code-guard"
zsh install/verify.zsh
```

Tiene que terminar con «Todo está instalado y funcionando.» Si dice «Algo no está bien», cada línea «Mal:» explica qué hacer. Si
una dice «falta terminar la instalación», te saltaste el paso 6.
Antes de correr un comando que borre algo, mira qué es. Si dice «hay Python compilado», alguien lo puso ahí para que corra en
lugar del código: averigua qué programa lo hizo. En los dos casos, si no lo logras, trátalo como una alerta. Y si una «Nota:»
dice «hay alertas abiertas», eso va primero: míralas con `mac-code-guard --pending`. Si dice «ya marcadas como revisadas»,
`--pending` no las muestra: están en «Registro», en la ventana. Si no las marcaste tú, o no sabes a qué se deben, trátalas
como una alerta.

Cierra las Terminales que ya estaban abiertas: siguen sin protección. Y lee ahora
[Qué hacer ante una alerta](../README.md#qué-hacer-ante-una-alerta), antes de necesitarlo. Para ver cómo es una, corre
`mac-code-guard --test-alert`. Se quita sola en 5 minutos o menos.

La orden `mac-code-guard` y npm-guard, que revisa los paquetes, solo funcionan en zsh.

## Actualizar

Pulsa «Instalar…» en «Estado» o en «Ajustes › Versión». Se abre la Terminal, que descarga la versión publicada, la compila, te
pide la contraseña, o la huella si la activaste para `sudo`, y termina sola. Si no eres administrador, lo mismo pasa en la
ventana, y macOS pide la contraseña de alguien que lo sea. Estos pasos son la alternativa manual, también para cuando no aparece
el botón.

**Si hay una alerta sin resolver, no actualices.** Primero haz lo que dice
[Qué hacer ante una alerta](../README.md#qué-hacer-ante-una-alerta). Hay una sola excepción: que sea una falsa alarma que
contaste en el repositorio, y que [CHANGELOG.md](../CHANGELOG.md) diga que la versión nueva la corrige.

1. Desde la carpeta del clon, corre esto:

   ```zsh
   cat "/Library/Application Support/MacCodeGuard/VERSION"
   git remote get-url origin
   git status --porcelain -uall
   ```

   El primero dice la versión que tienes instalada. El segundo tiene que decir la dirección de este repositorio, como en el
   paso 1 de «Instalar»: si dice otra, no sigas. El tercero no tiene que imprimir nada. Si imprime algo, tu copia tiene
   cambios: míralos con `git diff HEAD`, y abre los archivos nuevos, que salen con `??`. O los descartas tú, o no actualizas.

   Si las tres respuestas están bien, trae la versión nueva:

   ```zsh
   git switch main
   git pull --ff-only
   ```

   El primero hace falta si alguna vez actualizaste con «Instalar…», que deja el clon en la etiqueta de esa versión.

2. Lee en [CHANGELOG.md](../CHANGELOG.md) qué cambia. Si quieres ver el código, compara desde tu versión: por ejemplo,
   `git diff v1.0.0 HEAD`. Las versiones no van firmadas, así que mira con cuidado lo que cambie en `install/`, `launchd/` y
   `app/launcher/`. Si la etiqueta de tu versión no existe, no puedes ver qué cambió: no actualices.

3. Corre `zsh install.zsh` en esa carpeta. Si la vigilancia está andando no repite la búsqueda de malware, porque ya está
   mirando. Termina sin que tengas que confirmar nada, si no hay avisos sin revisar. Después sigue con el punto 4.

   O hazlo por partes, con los pasos [1](#1-comprueba-que-tu-mac-está-lista) a [7](#7-comprueba) de «Instalar». En el 1 no hace falta la revisión
   antes de la contraseña, porque la vigilancia ya está mirando. No te saltes el 5: hasta que corre, sigue funcionando la
   versión anterior. El permiso de Acceso total al disco solo lo tienes que dar otra vez si tienes encendido «Vigilar tu
   navegador» y cambió la app de la vigilancia.

   Si el 6 dice «Hay una alerta», mira en el registro cuál es. Si es una que tú ya marcaste como revisada, y sabes a qué se
   debe, atiende primero lo demás que esté sin revisar y sigue con el 7: vale la línea base que ya tenías. Si no la marcaste
   tú, haz lo que dice [Qué hacer ante una alerta](../README.md#qué-hacer-ante-una-alerta).

4. Cierra todas las Terminales que estaban abiertas y abre una nueva. En las viejas sigue cargado el npm-guard anterior.

## Desinstalar

**Si es porque salió una alerta, no desinstales.** El registro cuenta qué pasó, y se borraría. Primero haz lo que dice
[Qué hacer ante una alerta](../README.md#qué-hacer-ante-una-alerta).

1. Haz clic en el ícono y elige «Desinstalar…». Se abre «Ajustes» donde está el botón «Desinstalar…». Púlsalo y confirma: se
   abre la Terminal.

   Si prefieres empezar en la Terminal, corre esto. Hace lo mismo:

   ```zsh
   zsh "/Library/Application Support/MacCodeGuard/install/uninstall.zsh"
   ```

   Si zsh no encuentra ese archivo, corre `zsh install/uninstall.zsh` desde la carpeta del clon.

2. Contesta en la Terminal. A «¿Quitar también esas protecciones?» contesta `n`, o aprieta Intro, para dejar las de npm, pnpm,
   bun y yarn. Es lo recomendado: siguen sirviendo sin mac-code-guard. Con `s` se quitan. Si algo no se pudo quitar, dice qué
   y cómo arreglarlo. Corre el comando del punto 1 otra vez antes de seguir.

3. Contesta `s` a «¿Hacerlo ahora?». macOS te pide la contraseña, o la huella si la tienes activada para `sudo`. Quita el
   bloqueo de `/etc/hosts`, los agentes de arranque y la carpeta instalada, con tu lista de dominios y archivos. Termina con
   «Listo: mac-code-guard ya no está en esta Mac.»

   Si contestas que no, o si algo falla, muestra un comando que empieza con `sudo -k`: es este mismo paso, para cuando quieras.
   Si empezaste con el botón, pégalo en otra ventana de la Terminal, que se abre con ⌘N.
   Si tu usuario no es administrador, no te pregunta y muestra ese comando: haz este paso con un agente y
   [su guía](instalacion-con-agente.md#desinstalar). Si dice «no lo dejó mac-code-guard.», no corras todavía el comando que
   trae: mira primero qué es. Si no lo sabes, trátalo como una alerta.

4. Si le diste el permiso de Acceso total al disco, quítalo en Ajustes → Privacidad y seguridad → Acceso total al disco:
   elige MacCodeGuard y toca «−».

5. Cierra las Terminales abiertas. Si quieres, borra el clon y la carpeta
   `~/Library/Application Support/MacCodeGuard/respaldos`. Ahí están las copias de tus archivos, y las de `~/.npmrc` y
   `~/.yarnrc.yml` pueden tener contraseñas de npm. Si dejaste las protecciones, al lado queda `protections.json`, que dice cómo
   estaban antes esos archivos: sirve para quitarlas después, si vuelves a instalar mac-code-guard.

   Si analizaste repositorios, la imagen del sandbox ya se borró. Apple container y Colima se quedan, porque los puede usar
   otro programa.
