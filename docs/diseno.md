# Diseño

Qué se decidió al construir mac-code-guard, y por qué. Para usarlo no hace falta leer esto: mira
[Cómo funciona](como-funciona.md).

## Qué problema resuelve

La campaña «Contagious Interview» ataca a desarrolladores con ofertas de trabajo falsas. Entra por un repositorio, un paquete
de npm o un comando pegado en la Terminal, y roba contraseñas, sesiones del navegador, llaves y criptomonedas. Sus señales son
públicas y están en [Indicadores](indicadores.md).

mac-code-guard busca esas señales todo el tiempo, avisa de los cambios que un atacante necesitaría hacer y dificulta la
entrada por paquetes.

**Objetivos:**

- Que un desarrollador lo instale en una sesión con su agente, sin cambiar el repositorio.
- Que vea los navegadores también en segundo plano, sin abrirle esa puerta a otros programas.
- Que cada aviso diga qué pasó y qué hacer, en lenguaje simple.
- Que nadie lo desinstale por cansancio: pocos avisos falsos y ninguno repetido.

**Lo que no hace, a propósito:**

- No se actualiza solo.
- No manda las alertas a un servidor. Se quedan en cada Mac.
- No funciona en Windows ni en Linux.
- No firma las versiones, por ahora.
- No revisa las extensiones de Firefox ni las de Safari.

## Las partes

| Parte | Qué hace | Permisos |
|---|---|---|
| App de la vigilancia, `MacCodeGuard.app` | Abre el script de la vigilancia y nada más | Acceso total al disco, solo para vigilar tu navegador |
| Script de la vigilancia, `mac-code-guard.zsh` | Revisa y anota. No muestra nada | Los hereda de esa app |
| App del ícono, `MacCodeGuardBar.app` | Lee lo anotado y avisa | Ninguno especial |
| Búsqueda de versiones, `check-update.zsh` | Pregunta en GitHub con el acceso de la persona | Ninguno especial |
| npm-guard | Corre en la Terminal, antes de instalar un paquete | Los de la Terminal |

El código vive en `/Library/Application Support/MacCodeGuard`, donde solo escribe el administrador. Los datos viven en la
carpeta personal, y se leen siempre como datos.

## Decisiones

### Dónde vive el código y quién tiene el permiso

macOS no deja que un programa en segundo plano lea los perfiles de Chrome, y una extensión falsa es una de las formas de esta
campaña. Se compararon tres caminos:

| | A. Código protegido y una app con el permiso | B. En la carpeta personal, sin permiso | C. En la carpeta personal, con permiso |
|---|---|---|---|
| Ve los navegadores en segundo plano | Sí | No | Sí |
| Qué le cuesta a la persona | La contraseña al instalar y actualizar, y un paso en Ajustes | Nada | Un paso en Ajustes |
| Riesgo | Bajo, con las reglas de abajo | No ve las extensiones maliciosas | Cualquier programa podría cambiar el código y quedarse con el permiso |

**Se eligió A.** B no ve justo lo que hay que ver. C deja la Mac peor que antes. Desde la 1.6.0 el paso en Ajustes es
opcional: instalar y usar mac-code-guard no necesita el permiso, que solo hace falta para «Vigilar tu navegador». La persona
lo enciende en «Recomendaciones», que muestra el paso a paso; así, quien no vigila su navegador no da un permiso que no usa.

### Las reglas del Acceso total al disco

1. **Solo una app tiene el permiso.** Va firmada en la misma Mac con protección contra código inyectado (hardened runtime) y
   con una regla para macOS: solo launchd la puede iniciar. Así ningún programa la corre directamente con un entorno preparado.
   Se reemplaza solo si cambió su código, su ícono o esa regla, porque al reemplazarla macOS olvida el permiso.
2. **Nada que la persona pueda modificar decide qué corre con él.**
   - La ruta del script está escrita dentro de la app, que ignora los argumentos y las variables que reciba.
   - El script corre con `/bin/zsh -f`, que no lee `~/.zshenv`, y con un entorno nuevo de cinco variables.
   - La configuración, la línea base y la lista propia se leen como texto. Nunca se ejecutan.
3. **Solo corren programas del sistema, de carpetas donde solo escribe root.** Nunca git, ssh, brew, npm ni osascript, porque
   leen una configuración de la persona que puede correr otros programas.
4. **No sirve para sacar datos.** Si un archivo de inicio es un enlace a otro lugar, se compara pero no se copia ni se muestra.
   La vigilancia escribe solo en su carpeta de datos.
5. **Lo que usa git corre aparte.** La búsqueda de versiones tiene su propio agente de arranque, sin el permiso.
6. **La vigilancia no muestra nada en la pantalla.** Anota, y la app del ícono avisa.

### Dos niveles en la revisión inicial

La primera revisión de la Mac de un desarrollador casi siempre encuentra algo normal, como el acceso remoto encendido. Si todo
detuviera la instalación, nadie la terminaría. Si nada la detuviera, un malware que ya estaba quedaría como conocido.

- **Una ALERTA detiene la instalación.** Si es una falsa alarma, se corrige la regla en el repositorio: marcarla como revisada
  no alcanza, a menos que ya no se vea.
- **Unas pocas alertas pueden ser de la persona,** como una política de su trabajo o un cambio de DNS. Su «Qué hacer» empieza
  con «Si lo hiciste tú» o «Si lo pusiste tú». Si ella la marca como revisada, la instalación termina. Sin eso, la Mac de una
  empresa se quedaría sin línea base, y sin ella no se ven los cambios de red ni de acceso remoto. Si lo que encontró cambia,
  la marca ya no vale.
- **Cada AVISO lo confirma la persona**, de uno en uno. El agente explica y pregunta, pero nunca responde por ella.

### Qué es alerta y qué es aviso

Es alerta lo que coincide con una señal de un malware conocido, o lo que casi nunca hace un desarrollador y le sirve a un
atacante: una extensión de fuera de la tienda en Chrome, un proxy que aparece de repente. Es aviso lo que suele ser normal:
un navegador de pruebas, una tarea del editor, un certificado agregado a mano. También lo que no se puede distinguir, como
una extensión en un navegador con una tienda propia.

Un problema se anota cuando aparece y cuando se va, y no en cada revisión. Si una parte no se pudo revisar, la revisión queda
**incompleta** y nunca dice «Todo limpio». Tampoco si la persona marca ese aviso como revisado: el texto dice que hay partes que
no se pudieron revisar. El ícono sí deja de estar amarillo, porque quizá no puede dar el permiso, menos si además una revisión
falló o no se pudo guardar.

Un solo archivo que no se entiende, o un programa que arranca solo y que la persona no puede leer, sí se puede aceptar: algunos
nunca se van a poder leer, y la app no volvería a decir «Todo limpio». El de npm, pnpm, bun o yarn deja su fila en «No se sabe».

**Una alerta espera a una persona aunque ya no se vea.** El primer paso ante una alerta es desconectar la Mac, y eso corta la
conexión que se vio: si la alerta se fuera con ella, el ícono diría que todo está bien con el malware todavía ahí. Cuesta un
clic de más cuando algo se arregla solo. La marca de revisada dura lo que dura esa alerta: si vuelve, avisa otra vez.
Solo la de un cambio de red se recuerda, para ese mismo valor: un programa de desarrollo pone y quita su proxy cada día, y quien
ve rojo cada día deja de mirarlo.

### Un proyecto le gana a la configuración de la persona

npm, pnpm, bun y yarn leen también los archivos del proyecto, y un repositorio ajeno es justo por donde puede llegar malware.
npm-guard los lee él mismo, sin arrancar esos programas ahí, porque algunos corren código del proyecto con solo empezar. Lo
que cambia la espera, el registro o los scripts es amarillo y no rojo: muchos proyectos del trabajo tienen su propio
registro. La instalación, la vigilancia y npm-guard leen esos archivos con el mismo código, para no decir cosas distintas.

npm-guard busca la carpeta del proyecto como la busca cada gestor, y lee solo los archivos que ese gestor leería. Cuando no
se sabe si una carpeta es parte de un área de trabajo, cuentan las dos: basta con que una cambie el registro. Y una dirección
cuenta como la del registro público solo si es exactamente esa, porque la puede escribir un atacante.

### La espera se elige, pero no se apaga

La persona elige 1, 3, 7, 14 o 30 días. **No hay cero:** una espera apagada es lo que un atacante le pediría, y para una
sola orden cada gestor ya tiene su opción. El número se guarda junto al programa, donde solo escribe el administrador, y la
vigilancia compara con él. Así un programa de la persona puede bajar la espera en sus archivos, pero no sin que se avise. Una
espera más larga que puso la persona nunca se acorta.

### yarn: qué corre se sabe leyendo, y el de la versión 1 espera con un filtro

- **A yarn no se le pregunta su versión.** Con cualquier orden corre código del proyecto (`yarnPath`, complementos). npm-guard
  lee los mismos archivos que leería yarn. Si no alcanza para saber cuál corre, lo trata como el peor: uno que no espera y
  que corre todos los scripts.
- **yarn 1 tiene una sola opción para los scripts: corren todos, o ninguno.** npm-guard hace que no corra ninguno, y
  después corre él los del proyecto, que la persona ya vio, y los de los paquetes que permitió. Solo lo hace si es seguro
  que es yarn 1: los más nuevos se detienen con esa variable.
- **El script de un paquete permitido corre sobre una copia de lo que publica el registro.** El nombre de una carpeta de
  `node_modules` no dice qué hay adentro: un alias, un enlace o el mismo repositorio pueden poner otra cosa.
- **La lista de permitidos es la de npm,** y solo la de la persona. Una del proyecto no cuenta.
- **Lo que no corrió se dice al final, en cada instalación,** con las dos órdenes que lo arreglan. Es una línea, y puede
  cansar en un proyecto con muchos paquetes.
- **yarn 1 no tiene espera, y no se puede agregar con una opción.** Por eso, mientras corre, npm-guard abre un registro en
  `127.0.0.1` que le quita a cada paquete las versiones muy nuevas. Solo atiende en esta Mac, pide siempre al registro
  público, y termina con yarn.
- **El filtro no recibe la contraseña de npm,** ni los paquetes: yarn los descarga por su cuenta. Un programa de la persona
  que hable con ese puerto no consigue nada que no sea público.
- **Con otro registro principal no se usa.** Pediría al registro público los nombres internos de una empresa. Se dice que
  yarn no va a esperar, y por qué.
- **Nunca se repite una orden sin la espera.** Si un paquete privado no se encuentra a través del filtro, npm-guard se
  detiene y dice cómo seguir. Decidir solo que un scope es privado sería una forma de que un repositorio quite la espera.
- **Vive en la Terminal, y se dice.** En un editor, un script o un agente con bash, yarn 1 no espera. Los documentos y los
  textos de la instalación lo dicen en cada lugar donde se nombra la espera.

### Un proyecto nuevo se mira antes de instalarlo

`npm install` corre los scripts del proyecto sin preguntar, y las listas de scripts permitidos de npm y pnpm solo cubren los de
las dependencias. Un `git clone` y un `npm install` bastan para que corra el malware de un proyecto.

- **Siempre pregunta la primera vez, aunque no haya nada raro.** Decidir solo qué proyecto es seguro sería adivinar. Es una
  pregunta por proyecto, y después solo si aparece algo que no se mostró. También si la orden nombra un paquete, porque instala
  lo demás igual. Solo queda afuera el proyecto que nace ahí, donde todavía no hay nada que haya escrito otra persona.
- **Lo que no se sabe que es inofensivo se dice.** Buscar solo lo que se conoce como raro deja pasar lo que nadie pensó. Por eso
  hay listas de lo que se da por bueno: las opciones, lo que npm escribe de cada paquete y las claves de un `package.json` nuevo.
- **Se recuerda la carpeta, y no su nombre ni su dirección de git,** que un atacante puede copiar. Cuentan la ruta, el número
  de la carpeta en el disco y su fecha de creación: otro clon en el mismo lugar es otro proyecto.
- **De cada cosa se guarda un sello,** que cambia si cambia lo que importa de ella. El de un script lleva los archivos que
  nombra. El de los paquetes, solo de dónde vienen: si no, cada actualización preguntaría, y nadie leería la pantalla.
- **La lista de paquetes se lee sin arrancar el gestor, y lo que no tiene la forma que él escribe se rechaza.** Otro lector
  podría entender otra cosa. Cuenta el nombre de la dirección de donde se descarga, y no el que dice la lista.
- **Solo el malware conocido detiene en un proyecto de confianza.** Las vulnerabilidades se cuentan en una línea: casi todos
  los proyectos tienen alguna, y detenerse ahí enseñaría a saltarse la revisión. Cuando pregunta o se detiene por otra cosa,
  nombra hasta cinco de esos paquetes.
- **Lo que ya está en la lista de paquetes no espera.** Los gestores no resuelven otra vez lo que la lista ya dice, y
  npm-guard no les cambia eso: de esos paquetes solo busca malware conocido. Se dice en los documentos, porque quien clona
  un proyecto puede creer que la espera lo cubre.
- **Sin una Terminal no se aprueba nada.** Un agente que lee un repositorio puede estar siguiendo lo que dice el repositorio.
  El mensaje le pide que se lo muestre a la persona, y no le dice cómo saltarse la revisión.
- **«Sin correr código» solo se ofrece si es verdad.** Hay cosas que ninguna opción frena, como otra versión de pnpm que pide el
  proyecto.

### La lista propia

Cada persona puede bloquear otros dominios y vigilar otros archivos. Se compararon tres lugares para guardarla:

| Dónde | Por qué sí o por qué no |
|---|---|
| Un archivo en la carpeta de datos | No pide contraseña, pero cualquier malware lo podría cambiar. Descartado |
| Editar los indicadores en el clon | Choca con cada actualización, y deja quitar lo que viene de fábrica. Descartado |
| **Un archivo de root que solo suma** | Cada cambio pide la contraseña, y no puede apagar nada de fábrica. **Elegido** |

Un dominio propio da un aviso y no una alerta: pudiste visitarlo antes de agregarlo. Sus direcciones IP no se buscan, porque
muchos sitios comparten la misma.

### Las versiones nuevas nunca se instalan solas

Una actualización automática le daría a quien tome la cuenta del repositorio una puerta a todas las Macs. Por eso la búsqueda
solo avisa y explica. Quien instala es la persona, y su agente le muestra antes qué cambió en el código.

La app del ícono y la de la vigilancia se compilan en cada actualización. La de la vigilancia solo se reemplaza si cambió
su código o su ícono, para no pedir otra vez el permiso.

### Una sola ventana

La versión 1.0 tenía una ventana para el registro y otra para la lista, y ninguna decía qué estaba protegiendo la Mac. **Ahora
todo está en una,** con las secciones a la izquierda. Se abre en «Estado», que contesta primero lo que más importa: si hay que
hacer algo, y qué está puesto.

- **Un ✓ sale solo si se revisó hace poco.** Con cualquier duda dice «No se sabe»: un ✓ falso es peor que ninguno.
- **Solo npm-guard se puede apagar desde la ventana,** en «Ajustes › General» y sin contraseña. Un malware que controle
  la pantalla podría pulsar el mismo botón, por eso ninguna otra protección tiene interruptor: la vigilancia, la espera y las
  listas siguen siempre encendidas. Apagar npm-guard no cambia los ajustes propios de los gestores ni detiene la vigilancia.
- **La alerta tiene su propia ventana,** que sale sola encima de todo. Si saliera como una sección más, se podría pasar por alto.
- **Ninguna pregunta detiene la app.** Una alerta que llega mientras un cuadro espera una respuesta se avisa igual.
- **El registro es una tabla con el detalle abajo.** Se comparó con una línea de tiempo por día: la tabla muestra más en menos
  espacio, con lo más nuevo arriba.
- **Cada hallazgo es una fila, con su historia.** Antes eran dos líneas sueltas: que apareció y que dejó de verse. Si vuelve
  a salir después de terminar, es otra fila.
- **«Ya no se avisa: lo aceptaste» no es «Ya no está».** Lo que la persona aceptó y sigue en la Mac no se muestra como
  resuelto.
- **Los navegadores se muestran con lo que ya se encontró.** «Recomendaciones» no revisa nada por su cuenta: une lo que dejó
  la última revisión completa con lo que sigue abierto, y si no dicen lo mismo vale lo peor. Nunca muestra «Cumple» sin
  haber leído todo, y no apaga nada en un navegador.
- **El dibujo es de la versión 1.1.** No tiene la espera en «Ajustes», los proyectos en «Protecciones» ni las filas de los
  navegadores.

### LuLu se recomienda, y no es un aviso

La vigilancia no nota un `node` que habla con un servidor desconocido. LuLu, un cortafuegos gratis de otro proyecto, está
hecho para preguntar antes de dejar salir una conexión nueva. Por eso se recomienda, y se recuerda de vez en cuando. Se
compararon tres formas:

| Forma | Por qué sí o por qué no |
|---|---|
| Un aviso más del registro | Pondría el ícono en amarillo por una recomendación, y acostumbraría a ignorarlo. Descartada |
| Solo en el README | No recuerda nada. Descartada |
| **Una notificación de la app del ícono** | Ya guarda sus ajustes y sabe si queda algo por revisar. La vigilancia no se toca, y nadie pide un permiso nuevo. **Elegida** |

- **No compite con un aviso de verdad.** Sale solo si no queda nada por revisar. Si toca justo cuando sale otro aviso, espera
  al día siguiente.
- **El primero se cuenta desde la primera vez que la instalación está terminada y no queda nada por revisar.** La app se abre
  cuando la vigilancia todavía no dice nada, y el último paso puede quedar para otro día.
- **Quien borra LuLu lo vuelve a ver un mes después,** como quien desmarca la casilla. Así tampoco sale si una actualización
  quita la app un momento.
- **Se puede callar para siempre.** Otro programa también podría callarla, porque los ajustes de la app son de la persona:
  solo se perdería una recomendación.
- **La app no descarga ni instala LuLu.** Abre su página, que está escrita en el código, y solo mira si ya está instalado.

### La contraseña

Hay malware que roba contraseñas con cuadros falsos, así que los de verdad tienen que ser fáciles de reconocer: solo salen
después de que la persona hace algo. La contraseña siempre la recibe macOS. Nunca pasa por mac-code-guard ni por el agente.

### El análisis de repositorios (el sandbox)

Para mirar un repositorio **antes** de clonarlo, el guard lo descarga y lo lee en una máquina virtual desechable que se
borra al terminar, sin que nada del repositorio corra nunca en la Mac. Esa máquina no ve las carpetas ni la red de la
persona: el guard lo comprueba desde dentro, con un contenedor vacío, antes de descargar nada, y si no lo demuestra, no
descarga.

El primer motor es Apple `container`: cada contenedor es su propia microVM, con una red interna propia y el cortafuegos
dentro de la VM. Si no está o no se puede usar, sigue **Colima**: el guard crea su propio perfil privado con el runtime
**containerd** (`--runtime containerd`, sin activar el contexto de Docker, sin tocar `~/.ssh/config`, sin carpetas de la
Mac, sin agente de ssh y sin reenviar puertos). El perfil y el runtime de la persona —aunque su Colima use el runtime
`docker`— no se tocan: el guard nunca usa su perfil `default` y no necesita soportar otros runtimes de Colima.

Con Colima la red se cierra con un **cortafuegos dentro de la máquina virtual**, fuera del contenedor, que niega todo por
defecto y solo deja pasar al proxy del guard (una sola salida a internet, por los puertos 80 y 443, con la dirección que
el guard ya comprobó). El código del repositorio corre con un usuario sin privilegios, sin capacidades y sin poder
elevarlos, así que no puede quitar ese cortafuegos. La imagen del sandbox se arma desde la receta del guard; con
Colima se guarda una copia privada en la Mac y se carga en el containerd de cada perfil nuevo. La comprobación se repite
entera en cada análisis: si la configuración del motor cambia, se vuelve a verificar antes de exponer ningún dato.

La etiqueta de la imagen, como `mac-code-guard-sandbox:a3f81c9e27d4`, es una huella de la receta y del código que se usa dentro.
Con una etiqueta fija, quien actualiza seguiría analizando con el código viejo. Con la versión del guard, la imagen se armaría
otra vez en cada versión, aunque adentro no cambie nada. Las listas de dominios no cuentan, porque cambian a cada rato.

## Límites conocidos

- **Controlar la máquina virtual permitiría quitar el cortafuegos del sandbox.** La red se cierra desde dentro de la VM
  (en Apple container, la microVM de cada contenedor; en Colima, la VM del perfil), porque ninguna de las dos ofrece una
  salida cerrada desde fuera como pide el diseño; es más débil. Si un programa se escapa del contenedor y toma el control
  de la VM, puede quitar la regla y llegar a los servicios locales de la Mac. Escapar de la VM es mucho más difícil que lo
  que hace esta campaña, pero es un límite conocido, no una garantía: el análisis nunca dice que un repositorio «es
  seguro». El resto de la lectura de código y la instalación vigilada protegen lo que este límite no alcanza a cubrir.
- **Los datos y la vigilancia que corre son de la persona.** Un malware hecho contra mac-code-guard podría, sin la contraseña,
  marcar su propia alerta como revisada, o detener la vigilancia y el ícono. Si solo se detiene la vigilancia, el ícono lo
  dice. La línea base es distinta: con ella se puede esconder que algo es nuevo, pero no una señal conocida del malware.
- **Entre compilar y escribir la contraseña,** un programa de la persona podría cambiar lo compilado. El paso de administrador
  comprueba que esté completo, pero no puede saber si alguien lo cambió. Por eso los dos pasos van seguidos.
- **Las versiones no van firmadas.** Quien tome la cuenta que las publica podría cambiar lo que se instala como administrador y
  el texto del aviso. Lo compensa, en parte, que nunca se instalan solas, y que el aviso empieza con una frase que ese texto no
  puede quitar.
- **Los avisos dependen de la app del ícono.** macOS la abre otra vez si se cierra.
- **Otro programa le puede pedir a macOS que abra una copia de la app de la vigilancia,** y darle respuestas falsas de un
  servicio del sistema. No la puede correr directamente, y no afecta a la de siempre.
- **La versión de npm, pnpm o bun que usa un proyecto** no se conoce sin arrancarlos ahí. Una vieja puede ignorar la espera.
- **yarn 1 solo espera en una Terminal con npm-guard,** y yarn 2, 3 y 4.0 a 4.9 no esperan en ninguna parte.
- **Fuera de esa Terminal, yarn 1 corre los scripts de todos los paquetes.** Y después de una instalación con npm-guard,
  ese yarn enlaza todo otra vez, y `yarn check --integrity` falla ahí. No se puede evitar sin cambiar lo que yarn escribió.
- **La vigilancia no mira `~/.yarnrc.yml` si el único yarn es el de fnm, asdf o mise.** Se corrige en la próxima versión.
- **npm-guard sigue los archivos que un script nombra,** y no lo que esos archivos cargan por dentro. Seguirlos sería imitar
  a `node` y a la shell.
- **Es una lista de señales conocidas.** Un malware que no use ninguna no se detecta.

[Cómo funciona](como-funciona.md#lo-que-no-puede-hacer) explica qué significan para quien lo usa.
