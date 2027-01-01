# Cómo funciona

¿Tienes una alerta en la pantalla? Primero haz lo que dice
[Qué hacer ante una alerta](../README.md#qué-hacer-ante-una-alerta). Después vuelve aquí.

- [Las partes](#las-partes)
- [Qué significa cada tipo](#qué-significa-cada-tipo)
- [El ícono y las ventanas](#el-ícono-y-las-ventanas)
- [Qué revisa](#qué-revisa)
- [Las alertas](#las-alertas)
- [Los avisos, uno por uno](#los-avisos-uno-por-uno)
- [Navegadores abiertos por una prueba o un agente](#navegadores-abiertos-por-una-prueba-o-un-agente)
- [Tu lista](#tu-lista)
- [Las listas de dominios](#las-listas-de-dominios)
- [Los scripts de instalación permitidos](#los-scripts-de-instalación-permitidos)
- [Los paquetes: npm-guard y la espera](#los-paquetes-npm-guard-y-la-espera)
- [Cuándo te pide la contraseña](#cuándo-te-pide-la-contraseña)
- [Analizar un repositorio antes de clonarlo](#analizar-un-repositorio-antes-de-clonarlo)
- [Comandos](#comandos)
- [Versiones nuevas](#versiones-nuevas)
- [Antes de mandarle el registro a alguien](#antes-de-mandarle-el-registro-a-alguien)
- [Lo que no puede hacer](#lo-que-no-puede-hacer)
- [Lo que pregunta por internet](#lo-que-pregunta-por-internet)
- [Dónde queda cada cosa](#dónde-queda-cada-cosa)

## Las partes

- **La vigilancia** revisa la Mac y anota lo que encuentra. No muestra nada en la pantalla. Para vigilar tu navegador
  necesita el permiso de Acceso total al disco, porque sin él macOS no deja leer sus perfiles; es la única app que puede
  tenerlo, y solo se usa si enciendes «Vigilar tu navegador» en «Recomendaciones». Sin ese permiso revisa todo lo demás.
- **El ícono** de la barra de menú lee lo que anotó la vigilancia. Muestra los avisos, y abre
  [la ventana](#la-ventana) con lo que te está cuidando, el registro y tu lista.
- **La búsqueda de versiones** pregunta en GitHub si hay una más nueva y si hay listas de dominios nuevas. No tiene permisos
  especiales.
- **npm-guard** corre dentro de tu Terminal y revisa los paquetes antes de instalarlos.

## Qué significa cada tipo

| Tipo | Qué significa | Qué haces |
|---|---|---|
| **ALERTA** | Hay algo que se parece a un malware conocido, o un cambio con el que se podría espiar tu tráfico o entrar a tu Mac | Lo que dice la alerta, ya. Casi siempre es [esto](../README.md#qué-hacer-ante-una-alerta) |
| **AVISO** | Algo que suele ser normal, pero que también podría usar un atacante, o algo que no se pudo revisar | Léelo cuando puedas. Si lo reconoces, márcalo como revisado. Si no, no lo borres: averigua de dónde salió. Si no lo logras, trátalo como una alerta |
| **CAMBIO** | Cambió un archivo de inicio de la Terminal, o se perdió la copia con la que se compara | Si fuiste tú, o un programa que acabas de instalar, márcalo como revisado. Si no, no abras otra Terminal y no lo borres: averigua de dónde salió. Si no lo logras, trátalo como una alerta |
| **INFORMACIÓN** | Algo que conviene saber | Nada |
| **ACTUALIZACIÓN** | Hay una versión nueva | Pulsa «Instalar…» en «Estado» o en «Ajustes › Versión», o pídesela a tu agente |
| **LIMPIO** | Las revisiones que no encontraron nada, juntas en una línea | Nada |

**«Marcar como revisada»,** que en un aviso o un cambio dice «Marcar como revisado», quita eso de lo pendiente mientras no
cambie. Si cambia, vuelve a avisar. No arregla nada: si lo marcado es malware, sigue ahí, y el ícono ya no se pone en rojo
por eso. Los avisos también los puedes aceptar desde la Terminal. Las alertas solo se marcan desde la ventana.

**Una alerta no se va sola,** menos la de prueba. Si lo que encontró ya no está, por ejemplo porque se cerró una conexión,
su fila de «Registro» dice debajo del título «Ya no se ve», desde cuándo y cuánto duró. El ícono sigue en rojo hasta que una
persona la marque como revisada: lo que la causó puede seguir en la Mac. Si vuelve a aparecer, avisa otra vez, aunque la
hubieras marcado, menos un cambio de red. Y si no se puede comprobar que ya no está, por ejemplo porque el archivo donde se
vio quedó dañado, sigue como estaba.

**Aceptar algo no es que ya no esté.** Lo que marcaste como revisado y sigue ahí deja de avisar cuando se guarda la línea
base. En «Registro» dice entonces «Ya no se avisa: lo aceptaste», y no «Ya no está».

**Una alerta nueva tampoco esconde la anterior.** Si nadie la había marcado y ahora encuentra otra cosa en el mismo lugar,
debajo de «Antes:» sale lo que decía, resumido si es largo. Todas quedan en el registro.

**Un cambio de red que ya marcaste se recuerda.** Programas como Proxyman ponen su proxy al abrirse y lo quitan al cerrarse. Si
marcas esa alerta mientras el cambio sigue ahí, la próxima vez que el programa ponga lo mismo solo queda en el registro. Con
otra dirección u otro puerto, avisa en rojo. Si la marcas cuando ya dice «Ya no se ve», no se recuerda. Se recuerda solo el
último valor que marcaste.

## El ícono y las ventanas

El ícono es un candado:

| Cómo se ve | Qué dice |
|---|---|
| Con `</>` adentro | Todo limpio. Si dice «Nada nuevo», todavía hay alertas que alguien marcó como revisadas, hay partes que no se pudieron revisar, falta una revisión completa reciente, como cuando la Mac acaba de despertar, o falta revisar la espera que acabas de elegir |
| Amarillo, con un signo de exclamación | Hay avisos o cambios sin revisar, o una revisión quedó incompleta |
| Rojo y relleno | Hay una alerta sin revisar, aunque ya no se vea |
| Naranja, lleno a la mitad | Falta terminar la instalación. Elige «Ver qué falta…» en su menú: [ahí se termina](#falta-terminar-la-instalación) |
| Naranja y tachado | La vigilancia parece detenida, o no hay datos. Mira [abajo](#la-vigilancia-parece-detenida) |

Haz clic en él para ver el estado, los cambios sin revisar y estas opciones:

- **Ver qué falta…** sale solo mientras [falta terminar la instalación](#falta-terminar-la-instalación).
- **Abrir mac-code-guard…** abre [la ventana](#la-ventana).
- **Revisar ahora** pide una revisión completa.
- **Ocultar ícono** lo esconde. La vigilancia y los avisos siguen. Vuelve solo si hay una alerta o si la vigilancia se
  detiene. Para verlo antes, escribe `mac-code-guard --show-icon` en la Terminal.
- **Desinstalar…** abre «Ajustes» donde está el botón para [desinstalar](instalacion-manual.md#desinstalar). No quita nada
  todavía.

Los avisos llegan como notificaciones de macOS. Si no les diste permiso, no se ven: solo las alertas abren una ventana. El
menú te lo dice con «macOS no está mostrando los avisos». Se arregla en Ajustes → Notificaciones.

La ventana de una alerta sale sola y queda encima de todo hasta que la cierras. Cerrarla no marca la alerta como revisada.
«Ver registro» la abre en la ventana de mac-code-guard.

### La ventana

Tiene siete secciones, en la lista de la izquierda. Con el teclado, ⌘1 abre la primera y ⌘7 la última, y ⌘W cierra la ventana.
Al cerrarla, la vigilancia y el ícono siguen.

| Sección | Qué tiene |
|---|---|
| **Estado** | Cómo está la Mac, qué hacer primero si hace falta algo, lo que está sin revisar y [lo que te está cuidando](#lo-que-te-está-cuidando) |
| **Registro** | Una fila por cada alerta o aviso, con lo más nuevo arriba. Debajo del título dice si ya no se ve, desde cuándo y cuánto duró, y el detalle cuenta su historia. Si vuelve a salir después de terminar, es otra fila. Puedes filtrar, buscar, exportar y borrar. Elige una fila para ver el detalle y «Qué hacer», y para marcarla como revisada. El número de al lado es cuánto hay sin revisar |
| **Protecciones** | Qué se revisa y cada cuánto, los dominios bloqueados, los archivos de inicio, [los proyectos en que confías](#los-proyectos-en-que-confías) y [las listas](#las-listas-de-dominios). Aquí cambias [tu lista](#tu-lista), actualizas las listas de dominios y eliges [qué paquetes pueden correr scripts de instalación](#los-scripts-de-instalación-permitidos) |
| **Repositorios** | [Analizar un repositorio antes de clonarlo](#analizar-un-repositorio-antes-de-clonarlo), ver el resultado y los análisis anteriores |
| **Recomendaciones** | Lo que conviene hacer además de tener mac-code-guard: [LuLu](#la-recomendación-de-lulu) y [«Vigilar tu navegador»](#tus-navegadores), con el paso a paso para darle el permiso y cómo está cada navegador. Al lado, un número amarillo dice cuántas quedan por resolver |
| **Ajustes** | Mostrar u ocultar el ícono, encender o apagar npm-guard, [cuántos días esperar](#elegir-cuántos-días-esperar) antes de instalar una versión nueva, los permisos de macOS, el sandbox y la pregunta al clonar, la versión y el commit que tienes instalados, y [desinstalar](instalacion-manual.md#desinstalar) |
| **Información** | La licencia MIT a nombre de su autor y los proyectos que usa mac-code-guard, con su enlace |

La vigilancia no se apaga desde la ventana. Con
[tu contraseña](#cuándo-te-pide-la-contraseña) puedes quitar lo que tú agregaste a tu lista y elegir cuántos días esperar,
que nunca son cero. Quitar un proyecto de los que confías no la pide: solo hace que npm-guard pregunte otra vez.
npm-guard se apaga en «Ajustes › General» sin contraseña, y la vigilancia sigue igual.

**La ventana no abre páginas web por su cuenta.** «Ver en GitHub», «Abrir en GitHub», «Qué cambió» y los enlaces de
«Información» abren tu navegador, y solo en direcciones que conoce mac-code-guard. Si hay una versión nueva, «Qué cambió»
la muestra en «Registro». «Abrir la página oficial» abre la de LuLu. Para analizar un repositorio o descargar Apple container, la ventana pide a los programas del sandbox que
salgan a internet; [ahí está lo que se envía](#analizar-un-repositorio-antes-de-clonarlo).

### Lo que te está cuidando

Cada fila de «Estado» dice lo que encontró la última revisión:

| Fila | Qué mira | Si algo anda mal |
|---|---|---|
| Vigilancia de la Mac | Que la vigilancia haya contestado en los últimos 11 minutos, y que haya podido revisar cada parte que no tiene su propia fila | «Detenida». Mira [abajo](#la-vigilancia-parece-detenida). Si una parte no se pudo revisar, «No se sabe», con lo que faltó. Un solo archivo de los que se pueden aceptar no cuenta |
| npm-guard | Si está encendido, si tu Terminal lo carga y si npm bloquea los scripts que no aprobaste | «Apagado» si lo desactivaste. Los avisos de configuración se siguen mostrando |
| Espera de 7 días, o de los días que elegiste | Que esté puesta en la configuración de npm, pnpm y bun, y en la de yarn si encuentra yarn, y que nada la anule. La vigilancia mira el archivo de yarn solo si encuentra yarn en Homebrew, `/usr/local`, `~/.yarn`, Volta, nvm o corepack. Si tu único yarn es el de fnm, asdf o mise, no avisa si `~/.yarnrc.yml` pierde sus dos líneas: míralo con `mcg npm-guard estado`. No mira qué versión de cada uno tienes, y las de antes de npm 11.19, pnpm 11, bun 1.3 y yarn 4.10 no le hacen caso. yarn 1 solo espera en una Terminal con npm-guard | «Falta», con el aviso. «No se sabe» si acabas de cambiar el número y falta revisarlo, o si el número no se pudo leer |
| Pregunta antes de clonar (clone-guard) | Que la pregunta antes de clonar esté disponible en «Ajustes › Sandbox». Con «✓ Activa» dice en qué Terminales, y si falta tu aprobación en Codex | «Apagada» no es un problema: viene así, o necesita un sandbox o «Ajustes». «No se sabe» si la vigilancia no está dando datos |
| Dominios bloqueados | Que los de la lista sigan bloqueados en `/etc/hosts` | «Falta», con el aviso |
| Vigilar tu navegador | Que la opción esté encendida y, si lo está, que la vigilancia tenga el permiso | «Apagada» no es un problema. «Falta el permiso» dice que el paso a paso está en «Recomendaciones», y no cambia el ícono ni el estado de la app |
| Listas de dominios | Que la última búsqueda de listas nuevas, que hace la búsqueda de versiones cada 6 horas, haya salido bien y sea de hace menos de dos días | «✓ Al día» si no hay listas nuevas. «Hay listas nuevas» y cuáles, si las hay. «No se sabe» si todavía no se buscaron, si la última búsqueda falló o fue hace más de dos días, o si la vigilancia no está dando datos |

**«Falta» sigue ahí aunque marques el aviso como revisado,** hasta que lo arregles.

**«No se sabe» quiere decir que eso no se pudo comprobar,** no que esté mal: la vigilancia no contesta, esa parte de la revisión
falló o no terminó, o hay un archivo que no se entiende. Un ✓ sale solo si se revisó hace poco y estaba bien. Si sigue así
después de unos minutos, mira en «Registro» qué faltó.

**Marcar como revisado que una parte no se pudo revisar no quita la duda.** El título dice «Nada nuevo: hay partes que no se
pudieron revisar», y su fila, «No se sabe». El ícono deja de estar amarillo, menos si además una revisión falló o no se pudo
guardar: entonces dice «Una revisión quedó incompleta».

**Un solo archivo sí se puede aceptar** si el aviso es «No se pudo revisar un programa que arranca solo con la Mac» o «No se
entiende un archivo del navegador»: después de marcarlo, ya no cuenta. El de npm, pnpm, bun o yarn que no se entiende también
se puede marcar, pero su fila sigue en «No se sabe».

### Elegir cuántos días esperar

En «Ajustes», «Versiones nuevas de los paquetes» tiene 1, 3, 7, 14 o 30 días. Viene en 7. No hay cero: para no esperar una
vez, cada gestor tiene [una opción para esa orden](#no-esperar-una-vez).

1. Eliges otro número. Una confirmación dice qué cambia.
2. macOS pide la contraseña, porque el número se guarda donde solo escribe el administrador. Puede recordarla unos minutos
   y no pedirla. Si cancelas, no cambia nada.
3. Después se ponen al día tus archivos de npm, pnpm, bun y yarn, sin la contraseña. Antes de cambiar uno se guarda una
   copia.

- **Una espera más larga que pusiste tú se respeta.** Al pasar de 7 a 3 días cambia lo que decía 7, y no lo que decía 30.
- **Si un archivo no se pudo cambiar,** la ventana dice cuál y qué hacer. Para intentarlo otra vez, corre
  `mac-code-guard --update-wait 7` en la Terminal, con el número que tenías antes.
- **La vigilancia compara con el número que elegiste.** Si después un archivo espera menos, avisa. El de yarn lo mira solo
  si [encuentra yarn en los lugares de siempre](#lo-que-te-está-cuidando).
- **El cambio queda en «Registro»,** como información.
- **Con yarn 1, la espera solo vale en una Terminal con npm-guard.** [Aquí dice por qué.](#yarn)

### Tus navegadores

En «Recomendaciones», la tarjeta «Cuida tu navegador» tiene la casilla «Vigilar tu navegador». Encendida, mac-code-guard lee
tus navegadores; apagada, no lee ninguno y las secciones de navegador de [Qué revisa](#qué-revisa) no se revisan ni cuentan
como algo que faltó. Encenderla o apagarla no pide la contraseña: es un archivo de tu carpeta de datos. En una instalación
nueva viene apagada, y al actualizar desde una versión anterior queda encendida si la vigilancia ya tenía el permiso, y
apagada si no.

| La casilla | Cuándo sale | Qué muestra |
|---|---|---|
| **Apagada** | La opción está apagada | Una línea que dice que no se lee ningún navegador. No muestra estados viejos |
| **Encendida, con el permiso** | La vigilancia tiene el permiso | Una fila por cada navegador que tienes, con cuántos perfiles y extensiones tiene, y cómo está cada uno |
| **Encendida, sin el permiso** | Falta el permiso, o no se sabe si está | El paso a paso para darlo, con los botones «Abrir Ajustes…» y «Revisar otra vez». Hasta que el permiso esté, no se lee ningún navegador |

Encendida y con el permiso, la vigilancia revisa las secciones de navegador: los puentes (5), las extensiones (6), los
contactos (7), los perfiles y políticas (12), y la parte de navegadores de la sección 2. La primera vez que los revisa
guarda la parte de navegadores de la línea base, para que lo que ya había no salga como nuevo. Si después apagas la
opción, lo que se encontró de tus navegadores sigue en «Registro»; deja de contar lo que solo pedía el permiso.

Cada fila de navegador resume lo que ya encontraron esas secciones, y no es una revisión aparte:

| Estado | Cuándo sale |
|---|---|
| **Cumple** | Se leyó todo lo de ese navegador, el modo desarrollador está apagado, ninguna extensión se cargó desde una carpeta, y no hay nada suyo sin revisar en ninguna sección |
| **Revisa 1 cosa** | Dice qué es, en qué perfil y dónde se cambia. Si son más, dice cuántas |
| **Aceptado** | Hay algo que no cumple, y ya lo marcaste como revisado. Sigue diciendo qué es |
| **No se pudo revisar** | Hay un archivo dañado, o la última revisión completa falló o es vieja. Nunca sale como «Cumple» |
| **No se revisa** | Firefox y Safari. Dice dónde mirar tú sus extensiones |

- **«Copiar dirección»** copia la dirección de la página de extensiones, como `chrome://extensions`. Pégala tú en ese
  navegador: la app no lo abre.
- **El número amarillo junto a «Recomendaciones»** cuenta las recomendaciones que quedan por resolver:
  [LuLu](#la-recomendación-de-lulu), si no tienes LuLu ni Little Snitch y no marcaste «No me interesa, no me lo recuerdes»
  en su tarjeta, y «Vigilar tu navegador», si está apagada o encendida sin el permiso. Cuando no queda ninguna y un
  navegador dice «Revisa…», sale un «!» amarillo en su lugar. Los dos se van cuando lo arreglas o lo marcas como revisado, y
  ninguno cambia el ícono ni el estado de la app. Lo que falta por revisar lo sigue contando «Registro».
- **La app no apaga nada en un navegador,** y de esto no sale ninguna notificación nueva.
- **Lo que se ve sale de un archivo tuyo,** `browsers.json`, que cualquier programa tuyo puede cambiar. Uno falso podría
  mostrar «Cumple» en un navegador. El «!», «Registro» y «Estado» no dependen de ese archivo.

### La recomendación de LuLu

[LuLu](https://objective-see.org/products/lulu.html) es un cortafuegos gratis, de Objective-See, que pregunta cuando un
programa quiere conectarse a internet. Es un proyecto aparte, y lo que se dice aquí de él sale de su página. mac-code-guard
lo recomienda, pero no lo instala, no lo configura y no comprueba que esté encendido.

Una notificación, «Una recomendación: LuLu», lo recuerda un día después de que termine la instalación, y luego cada 30 días.
Si haces clic en ella, se abre «Recomendaciones», con lo que conviene elegir al configurarlo.

- **Para que no salga más,** marca «No me interesa, no me lo recuerdes» en esa sección. Si la desmarcas, la siguiente sale 30
  días después.
- **Si ya tienes LuLu o Little Snitch,** en la carpeta Aplicaciones de la Mac o en la tuya, no sale. Si lo borras, vuelve a
  salir unos 30 días después.
- **Espera un buen momento:** solo sale si no queda nada por revisar. Si toca justo cuando sale otro aviso, espera al día
  siguiente.
- **No es un aviso:** no cambia el color del ícono, no cuenta como algo sin revisar y no queda en el registro. Cuenta en el
  número amarillo de «Recomendaciones», como dice [Tus navegadores](#tus-navegadores).

### La vigilancia parece detenida

El ícono lo dice cuando la vigilancia no contesta desde hace 11 minutos. Corre esto desde la carpeta donde clonaste el
repositorio, y haz lo que diga cada línea «Mal:»:

```zsh
zsh install/verify.zsh
```

### Falta terminar la instalación

La vigilancia ya funciona, y falta guardar [la línea base](#qué-revisa), que es con lo que se sabe qué es nuevo en tu Mac. Pasa
una sola vez, al instalar: al actualizar se conserva la que ya tienes. Haz clic en el ícono y elige «Ver qué falta…». «Estado»
dice una de estas cosas:

- **«Falta que confirmes … avisos.»** Están ahí mismo, en «Sin revisar». Pulsa «Ver» en cada uno, lee qué es y, si lo
  reconoces, pulsa «Marcar como revisado».
- **«Hay algo que no se pudo revisar.»** «Registro» dice qué faltó y qué hacer. Marcarlo como revisado no alcanza.
- **«Solo falta un paso.»** Pulsa «Terminar la instalación», que sale también en «Registro» al marcar el último aviso. Revisa
  todo otra vez y guarda la línea base. Puede tardar dos minutos, y después el ícono dice «Todo limpio».

El botón hace lo mismo que `mac-code-guard --finish-install`, y tampoco confirma nada por ti.

## Qué revisa

Cada 10 segundos corren las secciones 1, 2 y 4. Cada 5 minutos corren todas. Las de navegador (5, 6, 7 y 12, y la parte de
navegadores de la 2) corren solo con [«Vigilar tu navegador»](#tus-navegadores) encendida y con el permiso que necesita.

| Sección | Qué mira |
|---|---|
| 1. Red | Conexiones abiertas con servidores de un malware conocido |
| 2. Procesos | Programas de un malware conocido, navegadores que otro programa puede controlar, y si el centro de notificaciones está congelado |
| 3. Arranque automático | Los programas que arrancan con la Mac: los que llevan señales de un malware conocido o corren node, y los nuevos |
| 4. Archivos de inicio de la terminal | Líneas sospechosas, contenido escondido y cualquier cambio en `~/.zshrc` y otros |
| 5. Puentes del navegador | Los programas de la Mac que una extensión puede abrir |
| 6. Extensiones | Las de un malware conocido, las que se cargaron desde una carpeta y las que tienen permisos muy amplios |
| 7. Contactos del navegador | Si algún perfil se conectó con los dominios maliciosos que ya conoce o con los de tu lista |
| 8. Archivos de malware | Un node escondido en `~/.local/bin`, programas escondidos en `~/Library/Caches` y la marca que un malware conocido deja en `/tmp` |
| 9. Bloqueo en /etc/hosts | Que los dominios de la lista sigan bloqueados |
| 10. Gestores de paquetes | Que sigan puestas las protecciones de npm, pnpm, bun y la Terminal, y las de yarn si lo tienes |
| 11. Otras familias de malware y tareas del editor | Archivos de InvisibleFerret, el instalador falso que trae a BeaverTail, y tareas de VS Code, Cursor, Windsurf o VSCodium que corren solas, también las de un archivo `.code-workspace`, en los proyectos de [tu carpeta personal](#lo-que-no-puede-hacer) |
| 12. Perfiles y políticas del navegador | Perfiles y extensiones nuevas, extensiones de fuera de la tienda, políticas que las imponen y el modo desarrollador |
| 13. Proxy, DNS, acceso remoto y certificados | Lo que permite desviar o leer tu tráfico, o entrar a tu Mac |

**Los navegadores** de las secciones 5, 6, 7 y 12 son Chrome, Chrome Beta, Chrome Canary, Chromium, Brave, Edge, Arc,
Vivaldi, Opera y Dia. Firefox y Safari no están cubiertos: si los tienes, el registro lo dice como información. Con «Vigilar
tu navegador» apagada, o sin el permiso que necesita, esas secciones no se revisan: no dan avisos ni alertas nuevos, no
salen como no revisadas y no cuentan como algo que faltó.

**Para saber si el acceso remoto está encendido,** la vigilancia mira primero si algún programa tiene los puertos 22, 5900 y
3283. Para eso los reserva un instante, sin atender a nadie, y los suelta. Si están libres, que es lo normal, el acceso remoto
está apagado. Si alguno está en uso, lo llama desde las direcciones de esta misma Mac que otro equipo podría usar. No le manda
nada y cuelga apenas contesta.

**Los archivos de inicio** de la sección 4 son `~/.zshenv`, `~/.zprofile`, `~/.zshrc`, `~/.zlogin`, `~/.zlogout`,
`~/.bash_profile`, `~/.bash_login`, `~/.bashrc`, `~/.profile`, `~/.config/fish/config.fish` y los de
`~/.config/fish/conf.d/`. No sigue a otros archivos que ellos carguen, ni busca en la carpeta que digan `ZDOTDIR` o
`XDG_CONFIG_HOME`. Para esos está [tu lista](#tu-lista).

**Las señales** que busca están en [Indicadores](indicadores.md).

**La línea base** es una foto de lo que había en tu Mac al terminar la instalación: programas de arranque, extensiones,
perfiles, red y certificados. Con ella se sabe qué es nuevo. Lo que coincide con una señal de un malware conocido es alerta
aunque esté en la línea base. La parte de los navegadores se guarda solo con «Vigilar tu navegador» encendida y con el
permiso: la primera vez que los revisa con el permiso, la vigilancia la agrega una sola vez, con lo que ya había.

## Las alertas

Cada alerta dice qué encontró y qué hacer. Casi todas piden lo mismo, en este orden: desconectar la Mac de internet, no
escribir contraseñas en ella, no borrar nada y, desde otro equipo, cambiar tus contraseñas y cerrar tus sesiones.
[Aquí está explicado.](../README.md#qué-hacer-ante-una-alerta)

| Alerta | Código | Por qué importa |
|---|---|---|
| Un programa está conectado a un servidor de un malware conocido | `c2_connection` | Alguien puede estar controlando la Mac en este momento |
| Está corriendo un programa de un malware conocido | `malware_process` | Está activo |
| El centro de notificaciones está congelado | `notifications_frozen` | Hay malware que lo detiene para que no veas los avisos de macOS |
| Otro programa puede controlar un navegador con tus sesiones | `real_profile_debug` | Así se roban sesiones abiertas sin saber las contraseñas. Mira [abajo](#navegadores-abiertos-por-una-prueba-o-un-agente) |
| Un programa sospechoso arranca solo con la Mac | `suspicious_launch_item` | Lleva una señal de un malware conocido o corre node |
| Un archivo de inicio tiene una línea como las que agrega un malware conocido, o algo escondido después de muchas líneas vacías | `rc_suspicious_line`, `hidden_content` | Corre cada vez que abres una Terminal. No abras otra |
| Una extensión puede abrir un programa sospechoso | `malware_native_host` | Le da al navegador acceso a la Mac |
| Una extensión es la de un malware conocido, o se cargó desde una carpeta | `malware_extension`, `unpacked_extension` | Puede leer lo que ves y haces en el navegador |
| Tu navegador se conectó con un servidor de un malware conocido | `c2_contact` | Algo en ese perfil lo contactó, quizá hace tiempo. [Así termina](#un-contacto-viejo-del-navegador) |
| Hay un node, un programa o una marca de un malware conocido, escondidos | `hidden_node`, `hidden_script`, `rat_lock_file` | Son los archivos que deja al instalarse |
| Hay un archivo o un paquete de un malware conocido | `campaign_file`, `campaign_package` | Es de InvisibleFerret, o del instalador falso que trae a BeaverTail |
| Una tarea que corre sola al abrir una carpeta descarga o esconde código | `autorun_task_malicious` | Un repositorio malicioso puede instalar así su malware. No abras esa carpeta en el editor |
| Una extensión no viene de la tienda, o un programa o una política la impone | `foreign_extension`, `external_extension`, `forced_extension`, `forced_policy`, `install_sources_policy` | Puede ser de tu trabajo. Si no la reconoces, no la pusiste tú |
| Cambió la configuración de red | `network_changed` | Con otro proxy o DNS se puede desviar tu tráfico |
| Se encendió el acceso remoto | `remote_access_enabled` | Alguien podría entrar a la Mac desde otra |

Algunas pueden ser algo que hiciste tú, como cambiar el DNS o encender el acceso remoto. Su «Qué hacer» lo dice: empieza con
«Si lo hiciste tú» o «Si lo pusiste tú». Si es así, y no te lo pidieron en una entrevista, una oferta de trabajo o una
página web, márcala como revisada en «Registro». Así tampoco detiene la instalación. Si después cambia lo que
encontró, vuelve a avisar. Las demás la detienen mientras sigan ahí, aunque las marques.

### Un contacto viejo del navegador

El navegador guarda con qué servidores se conectó. Por eso «Tu navegador se conectó con un servidor de un malware conocido»
sigue ahí aunque ya no pase nada, también si la marcas como revisada.

Primero haz [todo lo demás](../README.md#qué-hacer-ante-una-alerta). Solo cuando sepas qué fue y ya esté resuelto, borra ese
dato. **Lo haces tú, nunca tu agente:**

1. Mira en el detalle de la alerta qué navegador y qué perfil son. Ábrelo y escribe `chrome://version` donde va la dirección:
   ahí sale la carpeta del perfil.
2. Cierra el navegador por completo, con todas sus ventanas.
3. En esa carpeta, borra el archivo `Network Persistent State`. En algunas versiones está dentro de otra que se llama
   `Network`. Solo guarda datos de conexiones, y el navegador lo crea otra vez.
4. Espera la próxima revisión completa, que llega en unos 5 minutos. Si la alerta dice «Ya no se ve», márcala como revisada.

## Los avisos, uno por uno

La columna «Pregúntate» sirve para decidir si lo reconoces. Si la respuesta es no, no lo borres: averigua de
dónde salió. Si no lo logras, trátalo como una [alerta](../README.md#qué-hacer-ante-una-alerta).

| Aviso | Código | Por qué podría ser peligroso | Pregúntate |
|---|---|---|---|
| Un programa está conectado a una dirección que también usa un malware conocido | `c2_shared_ip` | La dirección es de Cloudflare y la comparten muchos sitios. Casi siempre es normal | ¿Reconozco el programa? ¿Se repite? |
| Un programa menciona un archivo de un malware conocido | `malware_mentioned` | Puede ser alguien que lo busca o lo borra, o algo que lo prepara | ¿Mi agente o yo lo estábamos buscando? |
| Otro programa puede controlar un navegador con un perfil vacío, o con uno que no se pudo saber | `empty_profile_debug`, `unknown_profile_debug` | Es lo que hacen las pruebas automáticas, y también un ladrón de sesiones | ¿Estoy probando una página, o lo hace mi agente? |
| Hay un programa nuevo que arranca solo, o uno que no se pudo revisar | `new_launch_item`, `unreadable_launch_item` | Así se queda un malware en la Mac | ¿Acabo de instalar algo con ese nombre? |
| Un archivo de inicio deja algo corriendo | `rc_background_block` | Hay malware que también lo hace. Algunas configuraciones, como prezto, son así | ¿Reconozco ese bloque? |
| Un archivo de inicio menciona un dominio de tu lista | `rc_own_domain` | Tú pediste vigilarlo | ¿Esa línea es mía? |
| Un archivo de inicio termina con muchas líneas vacías | `rc_blank_lines` | Hay malware que las usa para esconder lo que agrega después | ¿Las puse yo? Bórralas si no sirven |
| Hay un programa nuevo que las extensiones pueden abrir | `new_native_host` | Le da a una extensión acceso a la Mac | ¿Acabo de instalar un gestor de contraseñas o algo así? |
| Una extensión puede controlar el navegador y hablar con programas de la Mac | `powerful_extension` | Son los permisos que usaría una extensión maliciosa | ¿La instalé yo, y para qué la uso? |
| Tu navegador se conectó con un dominio de tu lista | `own_domain_contact` | Tú pediste vigilarlo | ¿Lo visité antes de agregarlo? ¿Es un subdominio? |
| Tu navegador se conectó con un sitio `.sbs` | `sbs_contact` | Los servidores de un malware conocido usan esa terminación. Otros sitios también | ¿Conozco ese sitio? |
| Hay un perfil o una extensión nueva | `new_profile`, `new_extension` | Alguien pudo agregarla | ¿La agregué yo? |
| Un programa le ordenó al navegador instalar una extensión | `new_external_extension`, `unrecognized_external_extension` | No la elegiste en la tienda | ¿Conozco el programa que la puso? |
| No se reconoce de dónde viene una extensión | `unrecognized_extension` | Puede ser de la tienda de otro navegador, o de otro lado | ¿De dónde la instalé? |
| El modo desarrollador de las extensiones está encendido | `developer_mode` | Permite cargar extensiones que no vienen de la tienda | ¿Lo uso ahora? Si no, apágalo |
| No se entiende un archivo del navegador | `damaged_browser_file` | Si ahí hay un problema, no se ve | ¿Todavía uso ese navegador? |
| La Mac no bloquea todos los dominios de la lista | `hosts_unblocked` | Algo cambió `/etc/hosts` | ¿Lo cambié yo? Vuelve a instalar para reponerlo |
| Falta una protección de npm, pnpm, bun, yarn o la Terminal, o algo la anula | `npm_age_missing`, `npm_wait_canceled`, `pnpm_wait_canceled`, `yarn_wait_canceled`, `npm_scripts_unguarded`, `npm_scripts_allowed`, `yarn_scripts_unguarded`, `pnpm_age_missing`, `bun_age_missing`, `yarn_age_missing`, `npm_guard_missing` | Sin ella puede entrar un paquete malicioso recién publicado | ¿La quité yo? Haz lo que dice el aviso para reponerla |
| No se sabe si npm, pnpm, bun o yarn siguen protegidos | `npm_settings_not_understood`, `yarn_settings_not_understood`, `settings_not_understood` | Su archivo tiene algo que mac-code-guard no entiende, y ahí se puede anular la espera | ¿Escribí yo esa línea? |
| Una tarea corre sola al abrir una carpeta en el editor | `autorun_task` | Un repositorio malicioso puede instalar así su malware | ¿Es de mi proyecto, y sé qué ejecuta? |
| Tu editor corre las tareas de los repositorios sin preguntar | `auto_tasks_enabled` | Basta con abrir una carpeta para que corra lo que trae | Apágalo, como dice el aviso |
| Tu tráfico pasa por un proxy | `proxy_configured` | Quien lo controla puede ver a dónde te conectas | ¿Lo puse yo, o es de mi trabajo, sin que me lo pidieran en una entrevista, una oferta de trabajo o una página web? |
| Esta Mac acepta acceso remoto | `remote_access` | Alguien con tu contraseña podría entrar | ¿Lo uso? Si no, apágalo |
| Esta Mac confía en un certificado que alguien agregó | `custom_trust_cert` | Con él se pueden leer y falsificar sitios seguros. El aviso dice cuándo se creó y su huella. Si hay varios con el mismo nombre, dice cuántos son y muestra hasta 20 | ¿Lo agregué yo, por ejemplo con mkcert o Proxyman, o es de mi trabajo, sin que me lo pidieran en una entrevista, una oferta de trabajo o una página web? |
| No se pudo revisar algo | `blocked` | Si ahí hay un problema, no se ve | ¿MacCodeGuard tiene el permiso? Si dice que la revisión falló o no terminó a tiempo, y se repite, es una [falla de mac-code-guard](#si-falla-mac-code-guard). No se puede aceptar |

## Navegadores abiertos por una prueba o un agente

Playwright, Puppeteer y los agentes que manejan un navegador lo abren con opciones para controlarlo. Un ladrón de sesiones
hace lo mismo, así que mac-code-guard mira **qué navegador** es y **qué perfil** usa:

| Qué navegador y con qué perfil | Qué sale |
|---|---|
| El navegador propio de la herramienta (Chromium, Google Chrome for Testing o chrome-headless-shell), con un perfil sin tus sesiones | Nada |
| Tu Chrome instalado, u otro navegador, con una carpeta de perfil sin tus sesiones | AVISO `empty_profile_debug` |
| No se pudo saber qué perfil usa, por ejemplo porque su carpeta ya no existe | AVISO `unknown_profile_debug` |
| Cualquiera, con tu perfil real, una copia de él o uno que no se pudo comprobar | ALERTA `real_profile_debug` |

Cuenta como **tu perfil real** si pasa una de estas cosas: el navegador se abrió sin decir qué carpeta usar, la carpeta está
dentro de la de un navegador, tiene una cuenta con la sesión iniciada, o tiene cookies iguales a las de tu perfil.

- **¿Sale el aviso cada vez que corres tus pruebas?** Usa el navegador que trae la herramienta en lugar del Chrome instalado.
  También puedes marcarlo como revisado: vale para ese programa mientras no cambie.
- **¿Sale la alerta y sabes que fuiste tú o tu agente?** Cierra tú ese navegador, y no se lo pidas a tu agente. Después
  ábrelo con una carpeta de perfil nueva, con `--user-data-dir`. No le des tu perfil a una herramienta. Cuando la alerta diga
  «Ya no se ve», márcala como revisada.
- **¿Sale la alerta y no fuiste tú, o no lo sabes?** Es una [alerta de verdad](../README.md#qué-hacer-ante-una-alerta).

## Tu lista

mac-code-guard ya trae una lista de dominios que bloquea y de archivos que vigila. Tú puedes sumar los tuyos. Lo que trae
de fábrica no se puede quitar.

**Desde la ventana:** haz clic en el ícono, elige «Abrir mac-code-guard…» y ve a «Protecciones». En «Dominios» está
«Agregar dominio…» y en «Archivos de inicio», «Agregar archivo…». Con «Quitar» solo se quita lo que dice «tuyo».

**Desde la Terminal:**

```zsh
mac-code-guard --list
mac-code-guard --add-domain ejemplo.com
mac-code-guard --remove-domain ejemplo.com
mac-code-guard --add-file ~/.config/zsh/alias.zsh
mac-code-guard --remove-file ~/.config/zsh/alias.zsh
```

Las cuatro que cambian la lista te dicen qué va a pasar, te preguntan si sigues y piden la contraseña de tu Mac. Así ningún
programa puede cambiarla sin que lo sepas. Si no se cambió nada, salen con 1.

**Un dominio** queda bloqueado en `/etc/hosts`: tu Mac deja de abrirlo. También sale un aviso si aparece en tus archivos de
inicio o en los contactos del navegador.

- **Los subdominios no se bloquean.** Si agregas `ejemplo.com`, `www.ejemplo.com` sigue abriendo. Agrégalo aparte.
- Un dominio con tildes o «ñ» se reconoce en tus archivos solo en la forma que empieza con `xn--`.

**Un archivo** tiene que estar en tu carpeta personal y medir hasta 512 KB. Se vigila igual que `~/.zshrc`: cada cambio y
cada línea sospechosa. Agrega aquí los archivos que carga tu `~/.zshrc`, y los que estén en la carpeta de `ZDOTDIR` o
`XDG_CONFIG_HOME`, si las usas.

- **Queda una copia de ese archivo en la carpeta de datos**, para saber qué cambió. Si tiene contraseñas, la copia también.
- La primera vez sale un cambio que dice «Se creó…». Es normal: márcalo como revisado.

**Los límites** son 50 dominios y 50 archivos, y 1 MB entre todos los archivos de inicio, los tuyos y los que ya se
vigilaban. Si algo no se pudo revisar por eso, sale un aviso. Tu lista se conserva al actualizar y se borra al desinstalar.

**¿Sirve para todos?** Un dominio malicioso o un rastro de malware que le sirva a cualquiera no va en tu lista: va en el
repositorio, con una versión nueva. Cuéntalo en [el repositorio](https://github.com/diegofcornejo/mac-code-guard).

**Sobre `/etc/hosts`:** lo de mac-code-guard va entre `# mac-code-guard inicio` y `# mac-code-guard fin`. Lo demás se conserva
igual, con tres detalles:

- Si escribiste a mano, dentro de ese bloque, dos líneas exactamente iguales a las de mac-code-guard, se van con el siguiente cambio.
- Si alguien borra una de las dos líneas de un dominio, la otra se queda, aunque después lo quites.
- Si le pusiste a ese archivo una lista de acceso (ACL), se pierde con cada cambio.

## Las listas de dominios

mac-code-guard usa cinco listas de dominios para mirar a qué se conecta el código de un repositorio. Las cinco vienen con
la instalación y se pueden actualizar sin esperar una versión nueva. [Indicadores](indicadores.md#listas-de-dominios) dice
qué tiene cada una y de dónde sale.

**Desde la ventana:** «Protecciones › Listas» muestra las cinco listas con cuántas entradas tiene cada una, la fecha de su
contenido y de dónde sale. Arriba dice la fecha de la última actualización, la de la última búsqueda y el botón «Actualizar
ahora». Cada fila tiene su botón «Actualizar», y una etiqueta «Hay una nueva» si esa lista cambió en el repositorio.

- **Si no hay listas nuevas,** no pide la contraseña y lo dice.
- **Si hay listas nuevas, macOS pide la contraseña al aplicar,** después de descargarlas y validarlas sin permisos. Si
  cancelas, no cambia nada. Lo que se descarga se lee como datos: nunca se ejecuta ni se interpreta.
- **Una descarga que falla o una lista dañada no reemplaza la que estaba,** y la fecha de la última actualización no cambia.
  La ventana dice qué pasó.
- **Las listas actualizadas quedan en la carpeta instalada y son del administrador,** como el código. Se conservan al
  actualizar mac-code-guard y se borran al desinstalar. Si una lista actualizada se borra a mano, se vuelve a la de fábrica.
  Los análisis de repositorios y el sandbox usan las listas que valen en esta Mac.
- **«Buscar un dominio»** dice en cuál de las cinco listas está, si coincide con una entrada o la cubre una terminación o un
  alojamiento compartido, y qué servidor RDAP le toca. No sale a internet.

La búsqueda de versiones, que corre cada 6 horas, también mira si hay listas nuevas en el repositorio y lo guarda en la
carpeta de datos, sin pedir permisos ni cambiar nada. En «Estado», la fila [Listas de dominios](#lo-que-te-está-cuidando)
dice «✓ Al día», «Hay listas nuevas» o «No se sabe».

En el repositorio, un flujo automático diario actualiza `suffixes.txt`, `shared_hosting.txt` y `rdap.txt`, y deja escrito
el manifiesto de las cinco. Las otras dos, `known.txt` y `pass_through.txt`, se editan a mano; para `known.txt` el flujo
abre o actualiza un issue con los dominios de OSV que nadie revisó, para que una persona los pase a la lista o a los que
quedaron fuera. Lo que cambia en el repositorio llega a tu Mac cuando pulsas «Actualizar» o «Actualizar ahora».

**El sandbox usa las listas que valen en esta Mac cuando se arma su imagen.** Si después actualizas las listas, la imagen no
se vuelve a armar. Los dominios maliciosos conocidos se comparan en tu Mac, con las listas al día.

## Los scripts de instalación permitidos

npm, con `strict-allow-scripts` puesto, solo corre los scripts de instalación de los paquetes que estén en la lista de
`allow-scripts` de `~/.npmrc`. yarn 1 hace lo mismo en una Terminal con npm-guard. Con yarn 2 o más nuevo, el permiso se
escribe en el `package.json` del proyecto.

**La lista base queda vacía:** una instalación nueva no permite los scripts de ningún paquete por su nombre. Cada paquete
que se necesite se agrega:

- **Desde la ventana,** en «Protecciones › Listas», «Scripts de instalación permitidos»: un buscador, la lista con botón
  «Quitar» y un campo «Agregar». Se escribe el nombre, como `sharp`, o con versión, como `sharp@1.2.3`. No pide contraseña;
  se guarda en tu `~/.npmrc`.
- **Desde la Terminal,** con `mcg npm-guard permitir sharp` y `mcg npm-guard quitar sharp`. Es la misma implementación y
  la misma lista.

**Al actualizar desde una versión anterior, se quitan de la lista los ocho nombres que agregaba mac-code-guard:**
`esbuild`, `sharp`, `prisma`, `@prisma/client`, `@prisma/engines`, `bcrypt`, `@swc/core` y `fsevents`. Solo se quitan los
que agregó la instalación, según lo que dejó anotado; los que agregaste tú, aunque se llamen igual que uno de esos, quedan,
y lo demás de `~/.npmrc` queda igual. Si la lista queda vacía y la línea es de mac-code-guard, se quita.

La lista se puede cambiar sin contraseña porque vive en tu `~/.npmrc`, como la espera. La vigilancia avisa si npm deja de
bloquear los scripts que no aprobaste.

## Los paquetes: npm-guard y la espera

Los paquetes maliciosos se suelen descubrir a los pocos días de publicados. Por eso hay dos protecciones: la espera, que
queda en los archivos de cada gestor, y npm-guard, que revisa en tu Terminal antes de instalar.

**La espera.** npm, pnpm, bun y yarn no instalan versiones con menos de 7 días, o de los días que
[elijas en «Ajustes»](#elegir-cuántos-días-esperar). Vale también para las dependencias de lo que instalas.

| Gestor | Desde qué versión espera | Dónde queda | Qué más pone mac-code-guard ahí |
|---|---|---|---|
| npm | 11.19 | `~/.npmrc` | npm solo corre los scripts de instalación de los paquetes que tú permitas |
| pnpm | 11 | `~/Library/Preferences/pnpm/config.yaml` | Nada más |
| bun | 1.3 | `~/.bunfig.toml` | Nada más |
| yarn 4.10 o más nuevo | 4.10 | `~/.yarnrc.yml` | `enableScripts: false`: yarn no corre los scripts de instalación de los paquetes |
| yarn 3 y 4.0 a 4.9 | No esperan | `~/.yarnrc.yml` | Lo mismo |
| yarn 2 | No espera | `~/.yarnrc.yml` | Lo mismo, pero [se detiene](#yarn) con la línea de la espera, que no conoce |
| yarn 1 | Solo en una Terminal con npm-guard | En ningún archivo: no lee `~/.yarnrc.yml` | Nada. En una Terminal con npm-guard solo corren los scripts de los paquetes que permitas. Fuera de ella corren los de todos |

Si un paquete necesita su script con yarn 2 o más nuevo, se permite en el `package.json` de la raíz del proyecto, con
`"dependenciesMeta": {"sharp": {"built": true}}`. npm-guard lo dice cuando nombras ese paquete.

**Lo que ya está en la lista de paquetes del proyecto se instala aunque sea nuevo.** La espera elige versiones cuando un
gestor resuelve qué instalar. Lo que ya está escrito en `package-lock.json`, `pnpm-lock.yaml`, `bun.lock` o `yarn.lock` no se
resuelve otra vez. De esos paquetes, npm-guard solo busca los que están en la lista de malware conocido. Vale para los cuatro
gestores. Si clonas un proyecto con una lista hecha ayer, la espera no te protege de lo que trae.

**Un proyecto puede cambiar todo eso.** Lo que diga un `.npmrc`, un `pnpm-workspace.yaml`, un `bunfig.toml`, un `.yarnrc` o un
`.yarnrc.yml` del proyecto le gana a lo tuyo. Cuando nombras un paquete, npm-guard lee los del proyecto donde lo instalas, y si
cambian la espera, el registro o qué puede correr código, sale en amarillo con el nombre del archivo.

**En los archivos de pnpm, una lista entre corchetes va en una sola línea.** Escrita a mano en varias, no se entiende. Si
está en tu configuración, sale el aviso «No se sabe si pnpm sigue protegido». Si está en el `pnpm-workspace.yaml` de un
proyecto, npm-guard dice que no lo entiende. Escríbela en una línea, o con un guion por cada elemento, que es como la
escribe pnpm.

### No esperar una vez

No hay una espera de cero días. Si necesitas ahora una versión muy nueva, dilo en esa orden. La revisión del paquete se hace
igual.

| Gestor | Opción |
|---|---|
| npm | `npm install x --min-release-age=0` |
| pnpm | `pnpm add x --config.minimumReleaseAge=0` |
| bun | `bun add x --minimum-release-age=0` |
| yarn | `yarn add x --no-time-gate` |

`--no-time-gate` es de yarn 4.15. npm-guard la entiende también con los yarn más viejos que reconoce, y se la quita a la
orden antes de correrla, porque no la conocen. Si no sabe qué yarn corre, la deja y lo dice.

### yarn

npm-guard se pone delante de `yarn` y de `yarnpkg`. **Qué yarn corre lo decide cada proyecto,** y no todos pueden esperar.
npm-guard lo averigua leyendo archivos, sin preguntarle a yarn, porque yarn corre código del proyecto con cualquier orden.

- **yarn 4.10 o más nuevo** espera por lo que dice `~/.yarnrc.yml`. Ahí van dos líneas, siempre juntas:
  `npmMinimalAgeGate`, en minutos, y `enableScripts: false`.
- **yarn 2, 3 y 4.0 a 4.9 no tienen espera.** npm-guard lo dice en amarillo, con el motivo. Quedan la revisión de lo que
  nombras y la lista de malware conocido.
- **yarn 2 se detiene** si encuentra en `~/.yarnrc.yml` una opción que no conoce, como `npmMinimalAgeGate`. npm-guard lo
  explica cuando pasa. Hay dos salidas: subir el proyecto a yarn 3 o más nuevo, o quitar esa línea y marcar el aviso como
  revisado.
- **yarn 2 o más nuevo no espera cuando pides una etiqueta,** como en `yarn add x@next`: instala la versión que tenga,
  aunque sea de hoy. Con `latest` sí espera. npm-guard lo dice en amarillo.
- **Desde yarn 4.17, un scope que tiene algo en `npmScopes` tiene su propia espera,** y no usa la general. Si no dice
  cuál, es de 1 día, el valor de yarn. Si tienes ahí el scope de tu empresa, sus paquetes esperan 1 día y no los que
  elegiste: para cambiarlo, ponle `npmMinimalAgeGate` a ese scope. Si un proyecto cambia la espera de un scope, sale en
  «Cambia tus protecciones».
- **El yarn que trae un proyecto (`yarnPath`) es un programa del proyecto.** Nunca cuenta como una protección, aunque su
  nombre diga 4.10 o más.
- **Si no se sabe qué yarn va a correr,** se dice en amarillo, y se trata como uno que no espera y que corre todos los
  scripts. Pasa cuando el `yarn` de tu Terminal es un programa intermedio, como los de Volta o asdf.
- **Con un proyecto que trae su propio yarn o plugins (`yarnPath`, `plugins`)** pregunta la primera vez con cualquier orden,
  también `yarn dev`, porque ese código corre siempre.

**yarn 1 no tiene ninguna espera, y por su cuenta corre los scripts de todos los paquetes.** Por eso npm-guard hace dos
cosas más con él: le pone un filtro, y [corre él los scripts](#los-scripts-de-instalación-con-yarn-1). El filtro abre en
`127.0.0.1` mientras corre yarn, y npm-guard le dice a yarn que pregunte ahí. El filtro le pide cada paquete al registro
público y le quita las versiones que no han esperado lo suficiente. Así yarn elige una anterior, también en las dependencias
de las dependencias. El filtro termina cuando termina yarn. En las pruebas con yarn 1.22, `yarn.lock` quedó igual, byte por
byte, que sin el filtro.

- **Solo funciona en una Terminal con npm-guard.** En un editor, en un script o en un agente que usa bash, yarn 1 no tiene
  ninguna espera. Los demás gestores sí, porque la tienen en sus archivos.
- **Tu contraseña de npm nunca pasa por el filtro.** yarn descarga los paquetes por su cuenta, sin pasar por él.
- **Una etiqueta que apunta a una versión muy nueva baja a una anterior.** Nunca baja a una versión marcada como obsoleta
  (`deprecated`) si hay otra.
- **Si ninguna versión esperó lo suficiente,** yarn se detiene con un error que no se entiende. npm-guard dice después qué
  paquete fue y cómo seguir.
- **Si el filtro no abre, yarn no corre.**

**El filtro solo se usa con el registro público.** En estos casos no abre. npm-guard dice en amarillo que yarn no va a
esperar, y por qué:

- El registro principal es otro, como el de una empresa. El filtro pediría los nombres internos al registro público.
- La orden o un archivo del proyecto cambian el registro o el proxy.
- Se pide instalar sin internet, con `--offline` o `--prefer-offline`: yarn usa lo que ya tiene guardado.
- Hay algo que el filtro no puede seguir: una contraseña de npm sin dirección o un certificado escrito dentro de
  `~/.npmrc`, un proxy o un archivo que no se entiende, o un proyecto que trae su propio yarn. El aviso dice cuál. Si es
  algo de tus propios archivos, yarn 1 no espera en ningún proyecto hasta que lo cambies.

**Con el filtro puesto, esto tampoco espera:** los scopes que tienen su propio registro, aunque sea el público, lo que viene
de git o de una dirección, y lo que el proyecto guarda en una carpeta (`yarn-offline-mirror`). Sale cuando pregunta por el
proyecto.

**Los paquetes privados de npmjs no se encuentran a través del filtro,** porque tu contraseña no pasa por él. Si yarn falla
por eso, npm-guard se detiene y nombra los paquetes. Nunca repite la orden sin la espera por su cuenta. Te da una línea para
`~/.npmrc`, como `@tu-empresa:registry=https://registry.npmjs.org/`, y dice lo que cuesta: desde entonces, con yarn 1 ningún
paquete de ese scope espera, en ningún proyecto. Agrégala solo si ese scope es de tu empresa.

### Los scripts de instalación con yarn 1

En una Terminal con npm-guard, yarn 1 ya no corre los scripts de instalación de los paquetes, si npm-guard reconoce que
ese yarn es yarn 1. npm-guard hace que yarn instale sin correr ninguno, y después corre él los de los paquetes que tú
permitiste. La lista es la misma de npm, la de `mcg npm-guard permitir`.

- **La instalación no deja ningún paquete permitido.** Cada paquete cuyos scripts de instalación se necesiten, como
  `esbuild`, `sharp` o `electron`, se agrega con `mcg npm-guard permitir esbuild` o desde «Protecciones › Listas», y
  después se corre `yarn install` si hace falta. [Aquí está la lista y cómo se cambia.](#los-scripts-de-instalación-permitidos)
- **Los demás ya no se construyen solos:** al terminar, npm-guard dice de cuáles no corrió el script.
- **El script de un paquete permitido no corre sobre lo que hay en `node_modules`.** Antes se compara el paquete, y todo lo
  que usa, con lo que publica el registro público, y corre una copia de eso. Ante cualquier duda no corre, y dice por qué.
- **Los scripts de tu proyecto corren como con yarn,** y en el mismo orden: `preinstall` antes de yarn y, después, los de
  los paquetes permitidos, los de los workspaces, `install`, `postinstall`, `prepublish` y `prepare`. Son los que viste
  cuando confiaste en el proyecto. Con `--production` no corren los dos últimos.
- **Un script que falla detiene los que siguen,** y la orden termina con su código. Si falla `preinstall`, no se instala
  nada.
- **`yarn install --force` los corre otra vez.** Puede hacer falta después de `yarn autoclean` o de `patch-package`, y
  npm-guard lo dice cuando pasa.
- **Con `yarn create` no corre ningún script de instalación.** Si el programa instaló paquetes, entra a la carpeta nueva y
  corre `yarn install`.
- **Los paquetes que vienen de git se instalan sin correr el código que los construye.** Se dice antes, en la pregunta. Uno
  que necesite construirse no va a funcionar así.
- **Si eliges `[c]` en la pregunta, no corre ninguno:** ni los del proyecto ni los de los paquetes.
- **`NPM_GUARD=off yarn install` deja a yarn como siempre,** con los scripts de todos.

**Dónde no protege todavía.** Un yarn 1 que corre fuera de una Terminal con npm-guard corre los scripts de todos los
paquetes: en un editor, en un script, con `command yarn` o con un agente que usa bash. Ese yarn, además, ve que la
instalación anterior fue distinta: enlaza todo otra vez, y ahí `yarn check --integrity` falla. Tampoco protege si
npm-guard no sabe qué yarn corre, como con el de Volta o asdf: dice en amarillo «no se sabe qué yarn va a correr», con
el motivo, y ese yarn corre los scripts de todos. `mcg npm-guard estado` también lo dice. También corre los de todos el yarn
1 que trae un proyecto (`yarnPath`), y se dice. `yarn global remove` sí retiene los scripts de los paquetes que quedan,
y `yarn workspaces run` no instala nada: corre scripts de tu proyecto.

**Con `yarn global` y `yarn create`, yarn 1 puede preguntar por otra versión.** Pasa cuando la que busca tiene menos días
que la espera. npm-guard lo dice antes.

**Si `yarn create` falla y el proyecto nuevo usa un yarn más nuevo que el 1,** repite la orden con `NPM_GUARD=off` delante:
ese yarn se puede detener porque la orden corrió sin scripts de instalación, y npm-guard lo dice cuando pasa.

**Los scripts de los paquetes permitidos no reciben lo que dicen `.npmrc` y `.yarnrc`,** como `target`, `runtime` o
`disturl`, porque lo puede escribir el proyecto: en un proyecto de Electron, un módulo nativo se construye para node y no
para Electron, y se nota al abrir la app.

### Cuando nombras un paquete

Antes de que `npm`, `npx`, `pnpm`, `pnpx`, `bun`, `bunx` o `yarn` descarguen un paquete que nombraste, npm-guard mira si:

- existe, y si su nombre se parece al de uno popular;
- está en la base de malware conocido, o tiene vulnerabilidades conocidas. Si es malware, muestra lo que cuenta el reporte,
  entre comillas y en inglés porque lo escribió otro, y su dirección en osv.dev;
- el paquete o la versión son muy nuevos, o casi nadie lo usa;
- corre código al instalarse;
- cambió quién lo publica.

Hace lo mismo con `pn` y `pnx`, los nombres cortos de pnpm, y con `yarnpkg`, que es el mismo yarn.

También con `corepack`, que corre esos gestores: `corepack yarn@4.12.0 add x` se revisa con esa versión, aunque el proyecto pida
otra. `corepack use` y `corepack up` cambian el gestor del proyecto y lo instalan, así que se revisan como esa instalación. Si
una carpeta trae un `.corepack.env`, que puede cambiar de dónde baja corepack el gestor, esa orden no lo lee, y se dice. Lo
mismo con `yarn`, `pnpm` y `npm`, si son los que puso `corepack enable`.

Algunos paquetes traen otros adentro, como `aws-cdk-lib`. De esos npm corre el código sin pedirte permiso, y npm-guard no los
revisa. Es normal en varios paquetes buenos, y por eso sale en gris y no pregunta.

Mira la versión que se instalaría con la espera que vale en esa carpeta. Si no entiende qué versión pediste, sale en amarillo.
Si no pudo preguntar cuántas descargas tiene, lo dice.

**No hay ✓ si se instalaría otra cosa.** Un proyecto puede cambiar ese paquete por otro (`overrides`, `resolutions`),
cambiarle el código después de descargarlo (`patchedDependencies`) o pedirlo ya de otra forma. Con `npx` y `npm create`, el
proyecto puede tener un programa o un paquete que se llama igual, y npm puede correr ese aunque escribas una versión, como en
`npx prettier@3.0.0`. Con `npx` puede además decir en su `.npmrc` qué paquete corre, y con `npm init`, aunque no nombres nada, qué
archivo. Tampoco hay ✓ si el proyecto ya deja que ese paquete corra código al instalarse. Todo eso sale en amarillo, con el motivo.

**Un paquete que ya instalaste no pregunta con `npx`.** `npx prettier` corre el que ya está en `node_modules`, y npm-guard no lo
revisa otra vez. Con una versión, como en `npx prettier@3`, avisa que puede correr ese solo hasta que confíes en el proyecto, y
no avisa si alguna vez que instalaste ahí `node_modules` estaba vacío. Si en `node_modules/.bin` hay un `sh` o un `node`, avisa
siempre, porque `npx` los busca primero ahí. De los demás que se llaman como uno de tu Mac avisa hasta que confíes, también si
están en una carpeta de más arriba.

**Lo que escribes en la orden les gana a los archivos.** Si npm puede leer una opción de dos formas, npm-guard no instala nada y
te dice cómo escribirla. Por ejemplo, para npm `--save=x` es instalar también un paquete llamado `x`. La espera se escribe solo
con un número entero, como `--min-release-age=3`. Con `1.5` o `7d` no instala nada, porque no sabe cuánto esperaría npm.
Si no encuentra la carpeta que nombra la orden, lo dice, y no sigue si no nombraste un paquete.

Los datos los pide siempre al registro público, `https://registry.npmjs.org`. Si npm, pnpm, bun o yarn van a usar otro, te dice
cuál. Si no entiende esa dirección, dice «otro registro» y no la muestra, porque puede tener una contraseña.

| Lo que sale | En tu Terminal | Sin una Terminal, por ejemplo con un agente |
|---|---|---|
| ✓ | Sigue solo | Sigue solo |
| Amarillo | Pregunta «¿continuar? [s/N]» | **Sigue**, y deja escrito el aviso |
| Rojo | Se detiene. Solo sigue si escribes «instalar» | Se detiene y sale con error |
| No se puede leer tu respuesta | Cuenta como un no: no instala nada, y lo dice | No pregunta |

**Una orden en segundo plano no puede preguntar.** Con `&` al final, o después de Ctrl-Z, npm-guard no puede leer lo que
respondes. Repite la orden sin `&`.

Con yarn, Ctrl-Z dentro de un tubo o de `$( … )` puede dejar la Terminal esperando. Pasa también sin npm-guard: sal con
Ctrl-C.

### La primera vez que instalas un proyecto

Un `npm install` a secas puede correr código del proyecto, y así puede llegar malware en un repositorio que te mandan. Por eso
npm-guard se detiene la primera vez en cada proyecto, antes de que npm, pnpm, bun o yarn empiecen:

```text
npm-guard: es la primera vez que instalas en «prueba-tecnica»

  ✗ Corre código al instalar:   preinstall → node scripts/setup.js
  ✗ Cambia tus protecciones:    .npmrc cambia la espera antes de instalar una versión nueva: de 7 días a ninguna
  ✓ 412 paquetes: ninguno está en la lista de malware conocido

  [s] Confío, instalar
  [c] Instalar sin correr código del proyecto
  [N] Cancelar
```

- **«Corre código al instalar»** son los scripts del proyecto y los archivos que el gestor corre solo. En rojo, los que
  descargan o esconden código. Muchos proyectos buenos corren código aquí: mira si esperabas eso de este. Con npm también
  salen aquí los paquetes que vienen de git, porque npm puede correr su código aunque no les des permiso.
  - En rojo, lo que hay en `package-lock.json` que npm-guard no conoce. npm le cree a esa lista igual que al paquete, y corre
    los `scripts` que diga. Si son unos `scripts` y no los pusiste tú, no sigas. Si es otra cosa, puede ser de una versión de npm
    más nueva que npm-guard: pregunta una sola vez por cada una.
  - Los paquetes que el proyecto, o la lista, toma como parte de otro (`bundleDependencies`, o `save-bundle` en `.npmrc`): de
    esos, npm corre el código sin mirar si les diste permiso. Lo hacen algunos proyectos que se publican como paquete. Una lista
    de una versión vieja de npm no dice cuáles corren código: de esa salen todos los que son parte de otro.
  - «package-lock.json pone otro-paquete donde se pide esbuild». npm saca el nombre de un paquete de su dirección. Si la lista
    no la dice, o no tiene la forma de siempre, le da el permiso del nombre con que lo piden. Así, uno que no conoces corre con el
    permiso que le diste a `esbuild`: no sigas. Tampoco si dice «con la dirección de esbuild».
  - Si en esa línea dice «puede correr», sale en amarillo: alguien pide ese paquete también con su propio nombre, o no se sabe si
    vale un cambio de `overrides`. Pasa en proyectos buenos que usan un paquete en lugar de otro y no guardan las direcciones.
    Pregunta si lo cambiaron a propósito.
- **«Ya hay paquetes instalados»** sale ahí mismo si el proyecto ya tiene algo en `node_modules`. Es normal si los instalaste
  tú. Si no, los trae el repositorio: borra esa carpeta antes de instalar. npm, pnpm y bun pueden usar lo que hay ahí sin
  descargarlo, y npm-guard no lo revisa. Mira las carpetas que usaría cualquiera de los tres, porque puedes instalar después
  con otro. También dice si en `node_modules/.bin` hay un programa que se llama como uno de tu Mac, por ejemplo `node`, porque
  ahí buscan primero.
  - Mira también las carpetas de más arriba, sin llegar a tu carpeta personal, porque un paquete puede usar lo que hay ahí. Si
    un día instalaste algo por error en una de esas, sale una vez en cada proyecto que tengas dentro.
  - Con `npm ci` también sale. npm casi siempre borra antes esa carpeta, pero no en todos los proyectos.
  - No sale si alguna vez que instalaste ahí `node_modules` estaba vacío, por ejemplo con `npm install zod` en un proyecto que
    acabas de crear, o con [c]. npm-guard lo recuerda, y el proyecto sigue siendo nuevo para todo lo demás.
- **«Paquetes de otro origen»** son los nombres de paquetes que pone el proyecto. Un paquete pide otro por su nombre, y npm le
  da el que tenga ese nombre en `node_modules`. El proyecto puede poner ahí uno suyo, con una carpeta que se llama igual o con
  un alias, que es descargar un paquete y guardarlo con el nombre de otro, como `"vite": "npm:rolldown-vite@7"`. Así, un paquete
  bueno que tiene tu permiso puede correr código que no es el que pidió.
  - En amarillo y cada uno en su línea, los que pide otro paquete: «"@esbuild/darwin-arm64" sale de packages/x y no del registro,
    y lo pide esbuild». Si no sabes por qué el proyecto hace eso, no sigas.
  - Qué piden los paquetes que tú permitiste, como `esbuild`, se lo pregunta al registro público, porque la lista del proyecto
    puede mentir. Esos salen primero, también en un proyecto en el que ya confías. Por los nombres del proyecto no pregunta,
    porque pueden ser privados. Tampoco por los paquetes que tú bajas de otro registro.
  - Son pocos KB por paquete, y se guardan en tu Mac. Si el proyecto pone nombres, pregunta también por los demás que
    permitiste. De los paquetes cuyos nombres npm-guard ya trae escritos, como `esbuild` y `sharp` (los que la instalación
    permitía de fábrica hasta la 1.4.0), solo mira si la última versión pide uno nuevo, y si no contesta, sigue. De los que
    agregaste tú, algunos son varios MB, y con una conexión lenta tardan hasta diez segundos: eso vale un día.
  - Si no contestó a tiempo por uno de los que agregaste, o por la versión que dice la lista, sale en amarillo: «no se
    pudo preguntar al registro público por esbuild». En un proyecto en el que ya confías, eso no pregunta.
  - En gris, los que no pide nadie. Es lo normal si el proyecto tiene otros dentro (`workspaces`). Si no pudo preguntar por
    alguno de los que permitiste, salen en amarillo: «y no se sabe quién los pide».
  - De cada carpeta dice también qué programas pone, como en «@mi/lib (programas: mi-lib)», porque un instalador puede buscar uno que
    npm-guard no conoce.
  - Los que vienen de un archivo del proyecto o de una dirección salen siempre, con el nombre que toman: «"helper" es en realidad
    file:helper.tgz, sin abrir: puede poner programas y otros nombres». Pueden traer un `node`, y npm-guard no los abre.
  - Con `--ignore-scripts` salen igual, porque esos nombres se quedan en `node_modules` y `npx` no mira esa opción. Pero en un
    proyecto en el que ya confías no preguntan hasta que instales sin ella.
  - También los que ya están en la lista de paquetes como una carpeta o con el nombre de otro, aunque nadie los pida todavía:
    el paquete que instalas después puede pedir uno de esos nombres.
- **«Reemplaza programas»** son los programas que puede correr el instalador de otro paquete sin saber que son otros. Al
  instalar, el gestor pone los de cada paquete en `node_modules/.bin`, y ahí se busca primero. Si uno se llama `node`, corre ese
  y no el de tu Mac. De las carpetas del proyecto salen todos los que se llaman como uno de tu Mac, también los de Homebrew.
  - De los paquetes que se descargan salen en rojo los que usan los instaladores, como `node`, `sh` o `python3`, menos los de su
    dueño: el paquete `npm` sí puede traer `npm`. Si el dueño viene de un registro que no es el tuyo, sale en amarillo.
  - De unos y otros, también los que se llaman como un paquete que pide uno de los que permitiste, como `node-gyp-build`, que lo
    corre el instalador de `bcrypt`. Si no hay uno así en tu Mac, dice «pone programas que puede buscar el instalador de otro
    paquete».
  - Con bun, un paquete puede poner todos los programas de una de sus carpetas, y `bun.lock` no dice cuáles son. Sale en amarillo,
    una vez por paquete: «herramienta pone todos los programas de una carpeta suya, y bun.lock no dice cuáles: puede haber un node».
  - La lista de pnpm no dice los programas de ningún paquete. Si trae uno que puede correr código, como `esbuild`, lo dice en gris
    cuando pregunta. Más abajo, en «Lo que npm-guard no revisa», está cómo mirarlo tú.
  - Sale también con `--ignore-scripts`, y otra vez después de [c], porque el gestor los pone aunque no corra nada.
- **«Cambia tus protecciones»** es lo que sus archivos cambian de tu configuración, o los paquetes que deja correr código.
  También la opción `scope`: con ella, npm descarga del registro de ese scope todos los paquetes que no tienen uno propio.
  También los paquetes que cambia después de descargarlos (`patchedDependencies`), aunque solo lo diga la lista de npm.
- **«Trae otros paquetes»** son los que vienen de git o de otro servidor, con su repositorio si se sabe cuál es. En rojo, los
  que en la lista tienen un nombre y se descargan de la dirección de otro. También los que tú permitiste, si la huella
  (`integrity`) que dice la lista no es la del registro. Con ella, npm comprueba lo que descarga.
  - npm guarda lo que ya descargó, y ahí busca por la huella, sin mirar el nombre: con la de otro paquete, instalaría ese.
    npm-guard le pone una opción a cada orden de npm (`prefer-online`) para que busque por la dirección. Cuesta cerca de un
    segundo más cada 300 paquetes. Sin internet, npm insiste cerca de un minuto antes de usar lo que ya descargó. Con
    `--prefer-offline` o con `--offline` no espera, y también busca por la dirección.
  - Con `packageExtensions`, npm 12 y bun le agregan paquetes a lo que pide otro. Dice a cuáles, y revisa los que agrega como si
    los pidiera el proyecto.
  - Si instalas con bun y no hay un `bun.lock` ni un `bun.lockb`, bun convierte la lista de otro gestor. En dos casos sale una
    vez en amarillo:
    - De `pnpm-lock.yaml` copia también a `package.json` lo que el proyecto configuró para pnpm: qué paquetes cambia y cuáles
      pueden correr código. npm-guard no lo mira. Míralo tú antes de seguir: está en `pnpm-workspace.yaml` y en la parte `pnpm`
      de `package.json`. Si además hay una de npm o de yarn, dice «puede convertir», porque no sabe cuál va a usar.
    - Si hay una lista de npm y un `yarn.lock`, bun puede usar cualquiera de las dos: npm-guard revisa los paquetes de
      ambas. Si `yarn.lock` no se entiende, sale en amarillo.
  - Si la lista es de una versión vieja de npm (`lockfileVersion: 1`), sale en amarillo: no dice todo lo que se instala.
  - Si a `package-lock.json` le falta la dirección o la huella de un paquete, npm la saca de `yarn.lock`. Si ahí sale de
    otro lugar, o es otro paquete, sale en amarillo con de dónde viene. Si `yarn.lock` no se entiende, también lo dice.
  - Si solo hay un `yarn.lock`, npm lo usa como lista, pero vuelve a preguntar qué necesita cada paquete. npm-guard revisa
    los que dice la lista, y siempre avisa en amarillo que puede haber más.
  - Con npm y bun solo se revisa el `yarn.lock` de yarn 1. Si es de yarn 2 o más nuevo, lo dice en amarillo.
- De cada tipo salen ocho, primero lo rojo, y de los nombres, los que pide otro paquete. Si hay más, dice cuántos faltan y si
  alguno está en rojo. Lo que ya hay en `node_modules` sale antes, y no cuenta entre esos ocho.
- **Los paquetes** son los de `package-lock.json`, `pnpm-lock.yaml`, `bun.lock` o `yarn.lock`. Se buscan todos en la lista de
  malware conocido, y nada más: [no se mira cuántos días tiene cada uno](#los-paquetes-npm-guard-y-la-espera). Si encuentra
  malware, muestra hasta 8 paquetes, cada uno con lo que cuenta su primer reporte y hasta dos direcciones. Si no pudo traer
  lo que cuenta un reporte, muestra solo la dirección, y se detiene igual. De los que tienen otras vulnerabilidades dice
  cuántos son y, cuando pregunta o se detiene, cuáles, hasta cinco.
  Si no se pudo mirar alguno, sale en amarillo y no hay ✓. Los de un registro privado no se buscan, para no
  mandar sus nombres a nadie. Si no entiende tu propio `~/.npmrc`, no busca ninguno, por lo mismo, y te lo dice.
  Tampoco hay ✓ si a la lista le falta un paquete que el proyecto pide, o si el proyecto cambia versiones de una forma que
  npm-guard no entiende (`overrides`). Pasa en algunos proyectos buenos, y por eso sale en gris.

**El ✓ sale solo si lo entendió todo.** Una opción que no conoce, una dependencia escrita de una forma rara, una carpeta que
no está o un paquete que falta en la lista salen aparte. Muchas veces no es nada malo: es que no sabe qué hace.

| Escribes | Qué pasa |
|---|---|
| `s` | Instala, y recuerda que confías en ese proyecto |
| `c` | Instala sin correr el código del proyecto, y no lo recuerda: la próxima orden pregunta otra vez. Solo sale si de verdad lo frena todo |
| Enter | No instala nada |

**Después no vuelve a preguntar,** salvo que aparezca algo que no te mostró: otro script, otra opción, un cambio en el archivo
que un script nombra. También si clonas otra vez el proyecto, si un paquete que viene de git cambia de versión, o la primera vez
que su lista de paquetes es de una versión vieja de npm, o que no la entiende, como cuando git deja en ella las marcas de un
conflicto. Y si el proyecto cambia de dónde sale un paquete: un alias nuevo, otro paquete en `overrides`, una carpeta con `file:`
o `link:`, un archivo, una dirección de otro servidor, o una carpeta de `workspaces` con un nombre que otro paquete pide. Cambiar
una dependencia normal no pregunta.

**Lo que escribe el propio yarn tampoco.** yarn 2 y 3 guardan en el proyecto los paquetes que descargan, en `.yarn/cache`, y
se puede pedir lo mismo a yarn 1 y a yarn 4. Lo que ya venía ahí te lo muestra la primera vez. Después, si una orden de yarn
termina bien en un proyecto en el que ya confías, y mientras tanto no cambió nada más de lo que te mostró, npm-guard recuerda lo
que yarn dejó. Hace lo mismo con `.pnp.cjs`. En un proyecto enorme no puede: si trae más de 2000 scripts, archivos y opciones
que mostrarte, cada orden que descarga un paquete ahí vuelve a preguntar.

**Las protecciones que quita yarn sí.** Cuando yarn 4.14 o uno más nuevo instala con una lista de paquetes de uno más viejo,
agrega opciones a `.yarnrc.yml` para que todo siga como antes. Tres de ellas quitan una protección: `enableScripts: true`,
`npmMinimalAgeGate: 0` y `approvedGitRepositories`. npm-guard pregunta por ellas aunque las haya escrito yarn, porque también
las puede traer un `git pull`. Con ese valor exacto, la pregunta dice además que yarn escribe esas mismas líneas, y que las
puso otra persona si no acabas de pasar a un yarn más nuevo. No dice quién fue, porque no lo puede saber. Si el proyecto
cambia más de 8 cosas de tus protecciones, esas dos líneas pueden quedar bajo «y N más». Si aceptas,
`yarn install` no pregunta otra vez, pero `yarn add x` sí las muestra siempre. Si no las necesitas, bórralas: yarn no las
vuelve a agregar.

**El malware conocido se detiene siempre,** también en un proyecto en el que confías. Solo sigue si escribes «instalar», y la
próxima vez se detiene otra vez.

**Sin una Terminal, por ejemplo con un agente,** un proyecto nuevo, o que cambió, no se instala. El agente te va a pedir que lo
mires tú. Entra a la carpeta del proyecto en tu Terminal, corre `mcg npm-guard confiar` y decide.


**Hay límites, y ninguno se pasa en silencio.** Si un proyecto pasa uno, npm-guard lo dice y no hay ✓:

| Límite | Qué pasa al pasarlo | Qué puedes hacer |
|---|---|---|
| Un script de instalación con más de 32 cambios de carpeta (`cd`), o de más de 1000 palabras | No se sabe qué corre. Sale en rojo, y pregunta cada vez que instalas | Lee ese script antes de confiar. Si el proyecto es tuyo, pásalo a un archivo y llámalo desde el script |
| Más de 10.000 proyectos en un área de trabajo (`workspaces`), o más de 100.000 carpetas para encontrarlos | Dice «tiene demasiadas carpetas o proyectos»: no se sabe qué corre en los que no leyó | Mira tú qué scripts tienen antes de confiar |
| Más de 60 segundos para leer los archivos de un proyecto | No instala nada, y lo dice | Un proyecto normal no tarda así: mira qué hay en esa carpeta antes de insistir |
| Más de 2000 scripts, archivos y opciones que mostrar | No puede recordar lo que cambia el propio yarn: cada orden que descarga un paquete pregunta | Nada: es el costo en un proyecto enorme |

**También pregunta cuando nombras un paquete,** como en `npm install zod`, porque esa orden instala también lo demás del
proyecto. En uno nuevo muestra lo mismo que un `npm install` a secas, y así decides una sola vez. Cuenta también lo que cambias en
la orden misma, menos la espera, como `--registry`, o con una variable. Pregunta aunque hayas permitido ese paquete con
`mcg npm-guard permitir`: el permiso es para un nombre, y no dice de dónde viene. En un proyecto en el que ya confías pregunta solo si
hay algo que no te mostró. Lo que cambia de tus protecciones sale ahí en amarillo, con el paquete.

**En un proyecto que nace ahí no pregunta.** Es una carpeta sin nada en `node_modules`, sin una lista de paquetes ni otro archivo
de npm, pnpm o bun, y sin un `package.json`, o con uno como el que deja `npm init`, que no pide ningún paquete. npm-guard lo
recuerda, y los demás paquetes que nombres ahí tampoco preguntan. El primer `npm install` a secas sí.

### Los comandos

| Comando | Qué hace |
|---|---|
| `mcg npm-guard estado` o `mcg npm-guard status` | Muestra la preferencia guardada y las protecciones de los gestores |
| `mcg npm-guard disable` | Apaga npm-guard hasta que lo vuelvas a encender |
| `mcg npm-guard enable` | Vuelve a encender npm-guard con las preferencias anteriores |
| `mcg npm-guard revisar express` | Revisa ese paquete sin instalarlo |
| `mcg npm-guard confiar` | Revisa el proyecto de esa carpeta y te pregunta si confías en él, sin instalar |
| `mcg npm-guard proyectos` | Muestra los proyectos en que confías |
| `mcg npm-guard olvidar` | Quita de esa lista el proyecto de esa carpeta, o el de la carpeta que le digas: npm-guard te pregunta la próxima vez |
| `mcg npm-guard permitir sharp` | Deja que npm, y yarn 1 en una Terminal con npm-guard, corran los scripts de instalación de ese paquete |
| `mcg npm-guard permitir electron@38.1.0` | Lo mismo, solo para esa versión |
| `mcg npm-guard quitar sharp` | Le quita ese permiso, también a sus versiones |
| `yarn add x --no-time-gate` | Con yarn, instala aunque la versión sea muy nueva. [Los demás gestores tienen la suya](#no-esperar-una-vez) |
| `NPM_GUARD=off npm install express` | Se salta la revisión, una sola vez. Con yarn 1 tampoco hay filtro, así que no espera, y corre los scripts de todos los paquetes |

**«Ajustes › General › Activar npm-guard»** y la Terminal comparten la misma opción. Viene encendida. El cambio
se guarda para tu usuario y se aplica a la siguiente orden en cada Terminal que ya cargó esta versión, sin interrumpir
instalaciones en curso. Si acabas de actualizar, abre una Terminal nueva.

Al apagarlo, npm-guard deja de intervenir en los comandos de los gestores. **Yarn 1 pierde el filtro de versiones
y puede ejecutar los scripts de todos los paquetes.** No se modifican las configuraciones nativas, la espera elegida,
los permisos ni la lista de proyectos de confianza. Las órdenes manuales de npm-guard siguen disponibles.
La excepción `NPM_GUARD=off` delante de una orden no cambia la opción guardada.

Puedes usar `mac-code-guard` en lugar de `mcg`. También se entienden en inglés: `status`, `check`, `trust`, `projects`, `forget`, `allow` y `remove`.

**Permitir un paquete es confiar también en lo que usa.** Si lo permites sin versión, como en `mcg npm-guard permitir electron`,
el proyecto elige cuál se instala, y puede elegir una vieja. Con la versión, como en
`mcg npm-guard permitir electron@38.1.0`, queda fijo ese paquete, pero no los que él pide: si pide otro con un rango amplio, como
`*` o `>=0.1`, el proyecto todavía elige qué versión de ese otro.

### Los proyectos en que confías

Se ven en la ventana, en «Protecciones», «Proyectos»: nombre, carpeta, cuándo confiaste por última vez y un botón «Quitar». En
la Terminal, con `mcg npm-guard proyectos`.

- **Quitar uno no pide la contraseña** y no borra nada del proyecto: solo hace que npm-guard pregunte otra vez. En la
  Terminal es `mcg npm-guard olvidar`.
- **Nadie agrega uno desde la ventana.** Se confía al instalar, después de ver lo que trae.
- **Los proyectos que nacieron vacíos no salen:** en esos no confiaste, y npm-guard solo recuerda que eran nuevos.
- **Si la lista está dañada, lo dice,** y npm-guard pregunta en todos tus proyectos. Nunca se muestra como vacía.

### Lo que npm-guard no revisa

- **El código de la aplicación,** que corre después, con `npm run dev`, `npm start` o las pruebas. Que un proyecto pase la
  revisión no quiere decir que sea bueno. **No corras un proyecto que te mandó alguien que no conoces.**
- **Lo que un script llama por dentro.** npm-guard sigue los archivos que un script nombra, en las carpetas a las que
  entra con `cd`. Se nota si cambia uno de esos. No sigue lo que esos archivos cargan o corren por dentro, ni lo que un
  script arma mientras corre, con `$(…)`, una variable o `eval`. Si `postinstall.js` carga `./lib/x.js`, un cambio en
  `x.js` no pregunta. Si un proyecto no es tuyo, mira qué cambió con `git diff` después de cada `git pull`.
- Lo que cambia en `node_modules` de un proyecto en el que ya confías, o de uno en el que esa carpeta estaba vacía cuando
  instalaste algo. Ahí también escriben npm, pnpm, bun y yarn, así que no avisa si un `git pull` pone un paquete en esa carpeta.
- Quién escribe en `.yarn/cache` mientras yarn corre. Si justo entonces un `git pull` en otra Terminal, o el script de un
  paquete, deja algo ahí o en `.pnp.cjs`, npm-guard cree que lo hizo yarn y no pregunta. Si cambia otra cosa de las que te
  mostró, sí.
- El paquete que corre `npx` sin una versión, como en `npx prettier`, si ya está en `node_modules`. Tampoco avisa si lo puso ahí
  el repositorio y no tú. Ni con una versión, si en un proyecto en el que ya confías aparece una carpeta de `workspaces` que se
  llama `prettier`: `npx prettier@3.6.2` puede correr esa.
- Quién pide los paquetes que pone el proyecto, si no es uno de los que tú permitiste. Ahí le cree a la lista, y si no está
  completa solo mira lo que piden el proyecto y los paquetes que él pide. bun, además, deja correr código a algunos paquetes que
  tú no permitiste.
- Con pnpm, qué programas trae cada paquete: `pnpm-lock.yaml` no lo dice. Si uno trae un programa que se llama `node`, el
  instalador de otro que permitiste, como `esbuild`, puede correr ese y no el de tu Mac. Para mirarlo tú, instala con
  `pnpm install --ignore-scripts` y corre `find . -ipath '*/.bin/node'`. Si no sale nada, sigue con `pnpm rebuild`, que
  corre lo que faltó. Si sale uno, pregunta antes de seguir.
- Con pnpm, si la lista cambia un paquete por otro que no busca ninguno de los que permitiste. Tampoco lo dice.
- Con bun, los programas que un paquete pone con una de sus carpetas (`directories.bin`), si todavía no hay `bun.lock`. Salen la
  próxima vez que instales, cuando bun ya escribió esa lista.
- Lo raro que haya en las listas de pnpm y de bun, si no cambia de dónde viene un paquete. En la de npm sí lo dice.
- Con bun, un paquete del registro que `overrides` cambia por uno de git o por una carpeta. Dice cuál se pone en su lugar. Si no
  hay lista y bun no le hiciera caso a ese cambio, instalaría el del registro sin que npm-guard lo revise.
- Una lista de una versión vieja de npm, sin lo que trae cada paquete. npm se lo pregunta otra vez al registro, y puede llegar un
  paquete con un programa que se llama `node`. Lo único que sale es que la lista es vieja.
- Lo que hay dentro de un paquete que viene de git, de una dirección o de un archivo del proyecto. De los de git dice el
  repositorio, y no el nombre que toman si nadie lo pide. Tampoco avisa si un `git pull` cambia ese archivo.
- Con qué nombre quedan los paquetes que solo la lista descarga de otro servidor. Dice cuál es el servidor y cuántos son.
- Lo que un instalador busca sin pedirlo en su `package.json`. Si ya confías en el proyecto y aparece una carpeta con ese
  nombre, no pregunta. Tampoco si es un nombre que uno de los paquetes de la tabla de nombres empezó a pedir después de
  esta versión de mac-code-guard, y su última versión ya no pide: sale en gris.
- Qué cambian las opciones que no conoce. Dice cuáles son, y nada más.
- Las dependencias de un paquete que nombras. A esas solo las cubren la espera y la lista de scripts, hasta la próxima vez que
  instales en ese proyecto.
- Otras órdenes que también pueden instalar paquetes, poner sus programas, aunque uno se llame `node`, o correr su código:
  `npm update`, `npm audit fix`, `npm uninstall`, `npm dedupe`, `npm rebuild`, `npm link`, `pnpm update`, `pnpm fetch`,
  `pnpm rebuild` y `bun update`.
- Los paquetes que sube `yarn global upgrade` si no nombras uno con su versión. Con `yarn global upgrade x@2.0.0`, o con
  `--latest`, sí revisa lo que nombras.
- El `node-gyp` que yarn 1 instala por su cuenta cuando corre un script que lo usa y no lo tienes. Lo trae del registro
  sin pasar por el filtro: no espera. En una Terminal con npm-guard ya no pasa al instalar, porque ahí yarn no corre los
  scripts. Fuera de ella, sí.
- Los scripts que corre un yarn 1 fuera de una Terminal con npm-guard.
  [Ahí corren los de todos los paquetes.](#los-scripts-de-instalación-con-yarn-1)
- Una orden que pasa por otro programa que no es corepack, o por el mismo pnpm, como `pnpm with 11 install`.
- Lo que instala un editor u otro programa sin pasar por la Terminal.
- La lista `bun.lockb`, que no sabe leer. Lo dice en amarillo.
- Las listas `pnpm-lock.yaml` del formato 13.0, y algunas de pnpm 8. Lo dice en amarillo.
- Lo que no viene del registro de npm, como una dirección de git. Eso sale en amarillo.
- Qué versión de npm, pnpm o bun usa ese proyecto, si no la corre corepack. Una más vieja puede no conocer la espera. De
  yarn sí lo averigua, y lo dice si no espera.
- Las Terminales que ya estaban abiertas al instalar o actualizar. Ciérralas y abre una nueva: en las que ya estaban
  abiertas yarn no se revisa.
- Lo que no carga `~/.zshrc`: una Terminal que no usa zsh, un script, o un agente que corre sus comandos con bash. La espera
  de npm, pnpm, bun y yarn 4.10 o más nuevo sí funciona ahí, porque está en sus archivos. La de yarn 1, no.

## Cuándo te pide la contraseña

Hay malware que roba contraseñas con cuadros falsos. Los de mac-code-guard salen **solo** en estos momentos:

- Al instalar o actualizar, en el paso de administrador. Es en la Terminal, y antes sale la orden completa, que empieza con
  `sudo -k`. Si usas un agente, te avisa antes de abrir el cuadro. Si no eres administrador y pulsas «Instalar…», el
  cuadro sale cuando la versión nueva ya se compiló.
- En la Terminal, justo después de que respondes «s» al último paso de desinstalar.
- Al darle el permiso en Ajustes.
- Justo después de que pulsas un botón para agregar o quitar algo de tu lista. En la ventana, macOS puede recordarla unos
  minutos y no pedirla.
- Justo después de que pulsas «Actualizar» o «Actualizar ahora» en «Protecciones › Listas» y hay listas nuevas. Si no hay
  nada nuevo, no la pide.
- Justo después de que eliges otro número de días en «Ajustes» y confirmas el cambio.
- En la Terminal, justo después de que respondes «s» a un cambio de tu lista.

Encender o apagar «Vigilar tu navegador» en «Recomendaciones» no pide la contraseña: es un archivo de tu carpeta de datos.

**Si sale un cuadro, tú no pulsaste nada y tu agente no te avisó justo antes, no es de mac-code-guard. No escribas la
contraseña** y trátalo como una [alerta](../README.md#qué-hacer-ante-una-alerta).

Si clonaste el repositorio por SSH, y tu llave está en un programa como 1Password o en el llavero, ese programa puede mostrar
su propia ventana cuando se buscan versiones nuevas. Si no sabes de qué es, cancélala: solo falla la búsqueda, y en unas horas
se intenta otra vez.

## Analizar un repositorio antes de clonarlo

Antes de un `git clone`, puedes analizar la dirección en una máquina desechable que se borra al terminar:

```zsh
mac-code-guard --analyze-repo https://github.com/alguien/prueba-tecnica
mac-code-guard --analyze-repo https://github.com/alguien/prueba-tecnica --install
```

Con `--install` también instala las dependencias de JavaScript dentro de esa máquina, para ver qué harían. El informe
dice «No lo clones (recomendación)», «Revisa antes» o «No se encontró nada sospechoso», con sus motivos. Nunca cambia el color del
ícono: el repositorio no se descarga en tu Mac.

Por defecto no se descarga ni se lee el código de los paquetes: se consultan OSV, las fechas de publicación de las
dependencias directas y el código del proyecto. Si quieres revisar también el código de todos los paquetes buscando
dominios, responde que sí a la pregunta en la Terminal, agrega `--review-package-code` o marca la casilla en la ventana
«Repositorios». Tarda varios minutos más y no ejecuta nada. Cuando no se revisa, el informe lo muestra como comprobación
omitida y no cambia la conclusión por sí solo.

El informe de la Terminal va con la decisión primero, las vulnerabilidades agrupadas por paquete y gravedad, los
indicadores por categoría y la cobertura en una sola tabla. Por defecto es el resumen (`--summary`); `--quiet` deja solo
el veredicto y los contadores, `--verbose` agrega la tabla de paquetes, `--full` todos los avisos únicos y `--json` el
documento estructurado. `--severity critical|high|medium|low` filtra el detalle sin cambiar los totales, y `--no-color`
y `--no-icons` quitan color e iconos. El avance muestra las seis etapas en orden, y la ventana «Repositorios» presenta
el resultado con la misma estructura.

Hace falta un motor de máquinas virtuales: Apple container (es gratis; necesita un chip de Apple y macOS 26 o posterior) o,
si ya lo tienes, Colima 0.10.3 o posterior. Con Colima, el guard usa un perfil propio con el runtime containerd, aparte
del perfil y del runtime que ya uses (por ejemplo, `default` con docker): no toca tus máquinas, tu configuración de ssh ni
tu contexto de Docker. Podman todavía no se conecta: muy pronto. Si no tienes
ningún motor, la orden lo dice y explica cómo descargarlo; mientras tanto, el resto de mac-code-guard sigue igual. La
imagen del sandbox se arma con su receta y las listas de dominios que valen en esta Mac cuando se arma (puede tardar unos
minutos), y queda en el motor de tu Mac (con Colima, en una copia privada que se carga en cada perfil nuevo). Se arma la
primera vez, y otra vez solo si una versión nueva de mac-code-guard cambia la receta o el código que va dentro; entonces la
anterior se borra. Cada análisis usa tu conexión, tu memoria y tu disco por un rato, y al terminar borra la máquina y sus
datos, que son solo de ella.

**Después de reiniciar la Mac, Apple container está apagado,** y la ventana lo dice. Se enciende solo cuando analizas un
repositorio, o con «Encender» en «Ajustes › Sandbox». La imagen sigue ahí: no se arma otra vez por eso.

**Recién instalado, a Apple container le falta su kernel de Linux,** y sin él no corre nada. mac-code-guard le pide que
descargue el que Apple recomienda, una sola vez y antes de armar la imagen. Son cerca de 700 MB: con una conexión lenta puede
tardar más de una hora. Apple container comprueba la descarga con una huella. Si ya lo tienes, no se descarga.

**Al desinstalar mac-code-guard se borran sus imágenes,** y la copia que se usa con Colima. Apple container, Colima y lo demás
que tengan se quedan, porque los puede usar otro programa.

### Preguntar antes de clonar

En «Ajustes › Sandbox» puedes activar «Preguntar antes de cada git clone»; también se enciende o apaga desde la Terminal
con `mac-code-guard clone-guard enable`, `disable` o `status`. En una Terminal nueva, antes de un `git clone` o
un `gh repo clone` de un dueño en el que no confías, pregunta qué hacer: analizarlo primero en el sandbox, clonarlo sin
analizar una vez, confiar siempre en ese dueño y clonarlo, o cancelar. Si no hay una Terminal donde responder, no clona y
deja escritas las órdenes para seguir. Con la opción apagada, `git` y `gh` funcionan como siempre.

Los dueños en los que confías se ven y se quitan en «Ajustes › Sandbox». Quitar uno no pide la contraseña: la próxima vez
vuelve a preguntar. También puedes agregar uno ahí, con la forma `github.com/alguien`.

### Avisos en tus agentes

En «Ajustes › Sandbox» puedes activar el aviso para Claude Code, Codex, OpenCode, Copilot, Gemini (Antigravity CLI o
Gemini CLI) y Pi. Con el aviso activo, cuando un agente va a clonar un dueño desconocido se detiene y te pregunta; los
dueños en los que confías pasan sin pregunta. El aviso se agrega a la configuración del agente con una copia en
`respaldos`, y al desinstalar mac-code-guard se quita. La primera vez, Codex pide tu aprobación: abre Codex y escribe
`/hooks`.

**Lo que sale de tu Mac al analizar:** al instalar dependencias, su código se ejecuta dentro de la máquina y sale a internet
por tu conexión, así que su servidor ve tu dirección. Se envían a OSV los nombres y versiones de los paquetes y, a los
registros de dominios, el dominio principal de lo que analizas. No se envían credenciales.

El informe separa lo que se ejecuta solo. Si algo del repositorio corre al instalar y no pediste instalar las dependencias,
sale en «Revisa antes» y te dice que lo analices con instalación. Si las pediste y la instalación vigilada terminó completa,
sin alertas ni avisos, eso pasa a «Se ejecuta solo» y no cambia la conclusión. Un archivo comprimido o binario que nada del
repositorio abre ni nombra se muestra como «Sin revisar» y tampoco cambia la conclusión.

## Comandos

Funcionan en una Terminal nueva, con zsh. `mac-code-guard --help` los muestra todos. `mcg` es el mismo comando y más corto; todo lo de npm, pnpm, bun y yarn va después de `mcg npm-guard` (por ejemplo, `mcg npm-guard estado`).

| Comando | Qué hace | Código de salida |
|---|---|---|
| `mac-code-guard --check` | Revisa todo ahora y lo muestra. No guarda nada | 0 sin alertas, 1 con alguna alerta, 5 incompleta |
| `mac-code-guard --request check` | Le pide a la vigilancia una revisión completa | 0 |
| `mac-code-guard --pending` | Lo que está sin revisar, en JSON | 0, o 3 si puede faltar algo |
| `mac-code-guard --accept KEY DIGEST` | Acepta un aviso, con el `key` y el `digest` que muestra `--pending` | 0 aceptado, 1 ya no está o cambió, 3 no se puede aceptar |
| `mac-code-guard --ack` | Marca como revisados todos los cambios | 0, o 3 si no se pudo escribir en el registro: siguen sin revisar |
| `mac-code-guard --list` | Lo que se bloquea y se vigila | 0, o 5 si tu lista no se puede leer |
| `mac-code-guard --add-domain DOMINIO`, y las otras tres de [tu lista](#tu-lista) | Cambia tu lista. Pregunta antes y pide la contraseña | 0 listo, 1 no se cambió nada |
| `mac-code-guard --finish-install` | Termina la instalación. Puede tardar dos minutos | 0 listo, 3 alerta, 4 faltan avisos, 5 no se pudo comprobar |
| `mac-code-guard --test-alert` | Crea una alerta de prueba. Se quita sola en 5 minutos o menos | 0 |
| `mac-code-guard --show-icon` | Vuelve a mostrar el ícono | 0 |
| `mac-code-guard --analyze-repo URL [--install] [--review-package-code]` | [Analiza un repositorio](#analizar-un-repositorio-antes-de-clonarlo) antes de clonarlo | 0 nada, 1 revisa antes, 2 no lo clones, 3 no se pudo, 130 cancelado |
| `mac-code-guard clone-guard enable\|disable\|status` | Enciende, apaga o muestra la pregunta antes de clonar un dueño desconocido | 0, o 3 si no se pudo guardar |
| `mac-code-guard --fix` | Revisa, y pone en marcha el centro de notificaciones si está congelado | Como `--check` |
| `mac-code-guard --request baseline` | Toma como conocido lo que hay hoy en la Mac. Solo se guarda si no hay alertas ni avisos sin aceptar | 0 |
| `mac-code-guard --update-wait 7` | Pone en los archivos de npm, pnpm, bun y yarn la espera que elegiste en «Ajustes». El número es el que tenías antes. No cambia el que elegiste | 0 listo, 1 si te toca hacer algo, y dice qué |

Con cualquiera de ellos, 2 significa que la opción está mal escrita. En los que la tabla no da otro significado, 3 quiere decir
que algo no se pudo guardar. **Con `--finish-install`, 3 es una alerta.**

**El 5 de `--check` no es una alerta.** Con «Vigilar tu navegador» apagada, o cuando tu Terminal no tiene Acceso total al
disco, `--check` no lee los navegadores y no sale 5 por eso. No hace falta darle el permiso a la Terminal, aunque el texto lo
aconseje: la vigilancia tiene su propio permiso y los lee cuando la opción está encendida. Por lo demás, 5 quiere decir que
algo no se pudo revisar.

## Versiones nuevas

La búsqueda corre cada 6 horas, y pregunta en GitHub si la última que salió bien fue hace más de 20. Solo trae la
información con `git fetch`: no cambia ningún archivo del clon y nunca instala nada. La versión publicada es la etiqueta
`vX.Y.Z` más nueva: lee el `VERSION` y el `CHANGELOG.md` de ese commit, y no avisa por lo que cambie en `main` hasta que
haya una etiqueta nueva. El `VERSION` de la etiqueta tiene que coincidir con su nombre.

Si hay una versión nueva, «Estado» muestra «Hay una versión nueva (X.Y.Z)» con un botón «Instalar…», y «Ajustes › Versión»
tiene el mismo botón. Al pulsarlo y confirmar, se abre la Terminal de Apple con `install/update.command`, que solo root puede
cambiar. Valida el clon, trae la versión publicada, la compila y corre el paso de administrador con `sudo`: pones la contraseña,
o la huella si la activaste para `sudo`. Después pone las protecciones, enciende la vigilancia, comprueba la instalación y la app
se reinicia con la versión nueva. Espera a que aprietes Intro, para que alcances a leer cómo quedó.

- **Nunca instala sola:** siempre hay que pulsar el botón y poner la contraseña o la huella. Sin eso, no cambia nada.
- **Con una alerta sin resolver no empieza.** Se mira al pulsar, al abrir la Terminal y justo antes de la contraseña. Si la
  vigilancia está detenida, primero busca malware conocido.
- **Cuando empieza a instalar, cerrar la ventana no lo corta:** termina solo.
- **Si no eres administrador,** no se abre la Terminal: lo hace la app, y macOS pide la contraseña de alguien que lo sea.
- **Si dice «Quedó a medias»,** la versión nueva ya está puesta y falta terminar. Corre el comando que muestra.
- **Para usar la huella con `sudo`,** hay que activarla una vez. Apple lo deja preparado: copia
  `/etc/pam.d/sudo_local.template` como `/etc/pam.d/sudo_local` y quítale el `#` a la línea de `pam_tid.so`. mac-code-guard no
  cambia ese archivo.

**El aviso de una versión nueva nunca te pide pegar un comando ni escribir una contraseña.** Lo que dice de los cambios lo
escribe quien publica la versión, y sale con «>» en cada línea. Si ahí te piden algo así, no lo hagas: alguien pudo tomar la
cuenta que publica.

Para buscar ahora, en la ventana, en «Ajustes › Versión» pulsa «Buscar ahora»; o en el menú del ícono, «Buscar
actualizaciones ahora». También desde la Terminal:

```zsh
zsh "/Library/Application Support/MacCodeGuard/check-update.zsh" --force
```

Si no puede, el menú dice «No se pudieron buscar actualizaciones» y el motivo. La vigilancia no depende de esto y sigue igual.

| Motivo | Qué haces |
|---|---|
| no hay conexión con GitHub, o tardó demasiado | Nada, si no tenías internet o estaba lento |
| GitHub no te da acceso | Entra a la carpeta del clon y corre `git fetch`: ahí git dice qué falta |
| no se encontró el clon, o no se sabe dónde está | Vuelve a instalar desde el clon que tengas ahora |
| macOS no deja leer el clon | Muévelo fuera de Escritorio, Documentos, Descargas e iCloud Drive, y vuelve a instalar desde ahí |
| otro programa usa el clon | Nada, si estabas usando git |
| no hay una versión publicada | Nada la primera vez. Si se repite, es una [falla de mac-code-guard](#si-falla-mac-code-guard) |
| la versión publicada está mal | El archivo VERSION de la etiqueta no coincide con su nombre o está mal. Nada la primera vez; si se repite, es una [falla de mac-code-guard](#si-falla-mac-code-guard) |
| la instalación está incompleta | Vuelve a instalar |
| hubo un error inesperado | Entra a la carpeta del clon y corre `git fetch`: ahí git dice qué falta. Si git no dice nada y se repite, es una [falla de mac-code-guard](#si-falla-mac-code-guard) |

Dos cosas que pueden hacer que falle siempre:

- **Si clonaste por SSH, una llave con frase** solo sirve si el agente de ssh o el llavero ya la tienen. La búsqueda no la
  puede pedir.
- **Un proxy puesto solo en tu Terminal** no se usa: la búsqueda no corre ahí. Ponlo en la configuración de git.

## Si falla mac-code-guard

Cuéntalo en [su repositorio](https://github.com/diegofcornejo/mac-code-guard), sin contraseñas ni llaves: qué hacías, qué
texto salió y qué versión tienes. Si vas a copiar algo del registro, lee antes lo que sigue.

## Antes de mandarle el registro a alguien

«Copiar detalle» y «Exportar…» esconden las contraseñas y los tokens que reconocen, **pero no todos**. Léelo antes de
mandarlo. En lo que sale de tus archivos de inicio se pueden ver, por ejemplo:

- una lista entre paréntesis escrita en varias líneas;
- lo que va dentro de `$(…)`;
- un valor que se le pasa a `read` con `<<<`;
- una contraseña en un texto de varias líneas que empieza con `<<`, si no tiene la forma `NOMBRE=valor`;
- una credencial con un nombre que no parece de una credencial.

## Lo que no puede hacer

- **No detecta todo.** Busca señales conocidas. Un malware que no tenga ninguna puede pasar.
- **Un robo que corre dentro de `node` y no deja ningún archivo conocido** no lo nota la vigilancia, aunque hable con un
  servidor desconocido. Un ataque puede empezar así, con un paquete o un proyecto que corres tú.
  [LuLu](#la-recomendación-de-lulu) puede ayudar con eso: está hecho para preguntar antes de dejar salir una conexión nueva.
- **Un programa que ya estaba y cambia** solo se nota si ahora lleva una señal conocida. Pasa con los de arranque
  automático: se compara el nombre del archivo, no lo que dice.
- **De `/etc/resolver`, donde se elige el DNS de un dominio,** la línea base guarda solo los nombres de los archivos. Uno que ya
  aceptaste puede cambiar sin una alerta. Ahí solo puede escribir un administrador.
- **Si un programa tiene un puerto del acceso remoto, hace falta una red para saber si se puede entrar.** Sin red, o si no
  contesta a tiempo, la revisión queda incompleta y el registro dice por qué. Lo que ya estaba abierto sigue abierto. La
  vigilancia lo vuelve a mirar sola en la próxima revisión completa.
- **Si tienes encendido el acceso remoto,** su propio registro muestra en cada revisión completa una conexión de esta Mac con
  ella misma, o varias si tiene más de una dirección.
- **Un cambio de red igual a uno que ya reconociste, como un proxy en la misma dirección y puerto,** no pone el ícono en rojo,
  aunque lo haya hecho otro programa: solo queda en el registro.
- **No se defiende de un malware hecho contra él.** Tus datos y la vigilancia son tuyos, y cualquier programa que corra con tu
  usuario los puede tocar sin la contraseña. Podría marcar su propia alerta como revisada, y el ícono no se pondría en rojo.
  También podría detener la vigilancia y el ícono. Si solo se detiene la vigilancia, el ícono lo dice. Cambiando la línea base
  podría esconder que algo es nuevo o que cambió la red, pero no una señal de un malware conocido. También podría agregar un
  proyecto a los que npm-guard toma como de confianza, o cambiar lo que npm-guard guardó del registro público
  (`npm-answers.json`) para que no avise de un paquete cambiado, o cambiar la lista de scripts de instalación permitidos en
  tu `~/.npmrc`. Sin la contraseña no puede cambiar el código, tu lista, las listas de dominios actualizadas ni el bloqueo
  de `/etc/hosts`. Tampoco el número de días que elegiste, aunque sí puede cambiar la espera en tus archivos de npm, pnpm,
  bun y yarn: la vigilancia avisa si queda por debajo de ese número.
- **Si la línea base no se puede leer, algo que ya aceptaste puede salir otra vez como nuevo.** Pasa con un proxy, con el
  acceso remoto y, si tampoco se puede leer lo que marcaste como revisado, con cualquier cosa. Avisa de más, nunca de menos.
  Míralo y márcalo otra vez.
- **Si otra persona usa la misma Mac con su propio usuario,** la vigilancia y el ícono también le corren a ella, pero sin
  terminar de instalar: ve «Falta terminar la instalación». Para quedar protegida, tiene que instalarlo
  también con su usuario.
- **Las tareas del editor solo se buscan en tu carpeta personal,** hasta 7 carpetas de profundidad. No se miran los proyectos
  de otro disco, ni los que estén dentro de una carpeta escondida o de una donde no suele haber proyectos tuyos: `Library`,
  `Pictures`, `node_modules`, `vendor`, `build`, `dist`, `target` y otras así.
- **De dónde viene una extensión lo dice el navegador,** en un archivo que un malware puede cambiar. Si ahí dice que una
  extensión falsa viene de la tienda, o que es parte del navegador, no sale como de fuera de la tienda. Las que usan el nombre
  de una extensión maliciosa conocida sí salen.
- **Entre compilar y escribir la contraseña** hay un momento en el que otro programa tuyo podría cambiar lo que se va a
  instalar. Por eso la guía pide hacer esos dos pasos seguidos.
- **Las versiones no van firmadas.** Si alguien toma la cuenta de GitHub que las publica, podría cambiar lo que se instala
  como administrador, lo que corre con Acceso total al disco y la guía que sigue tu agente. Por eso nunca se instalan solas, y
  tu agente te muestra los cambios antes.
- **El texto del aviso de una versión nueva** también lo escribe esa cuenta, y llega a todas las Mac sin instalar nada.
  [Ese aviso nunca te pide pegar un comando ni escribir una contraseña.](#versiones-nuevas)
- **Los avisos dependen del ícono.** Si esa app no corre, la vigilancia sigue anotando, pero no te enteras. macOS la abre
  otra vez si se cierra.
- **Si se reemplaza la app de la vigilancia,** macOS olvida el permiso y hay que darlo otra vez, si quieres vigilar tu
  navegador. Solo se reemplaza cuando cambia su código o su ícono.
- **La app de la vigilancia solo la inicia macOS.** Si otro programa la corre directamente, macOS la cierra. Pero un programa
  todavía le puede pedir a macOS que abra otra copia, y podría darle a esa copia respuestas falsas del sistema. A la de siempre
  no la afecta.
- **Bloquear un dominio en `/etc/hosts`** no detiene a un programa que use la dirección IP o que pregunte por otro lado.

### Después de actualizar las Command Line Tools de Apple

mac-code-guard usa el Python que viene con ellas. Cuando se actualizan, la vigilancia y el ícono siguen funcionando, pero
pasan dos cosas hasta que lo instales otra vez:

- `verify.zsh` termina con 1 y dice «el Python que anotó la instalación ya no se puede correr».
- Tu lista no se puede cambiar. Dice «No se cambió nada: a mac-code-guard le falta una parte. Vuelve a instalarlo.»

Se arregla repitiendo la instalación desde el clon, sin desinstalar: corre `zsh install.zsh` en esa carpeta, o pídeselo a tu
agente.

## Lo que pregunta por internet

| Qué pregunta | A quién | Cuándo |
|---|---|---|
| Las direcciones de los dos dominios maliciosos de su lista | Cloudflare | Cada 5 minutos, y con `--check` |
| Si hay una versión nueva | GitHub | Más o menos una vez al día |
| Los datos de cada paquete que nombras | El registro de npm y la base de vulnerabilidades OSV | Cuando lo nombras |
| Los nombres y versiones de los paquetes públicos de un proyecto | OSV, y el registro de npm si el proyecto pide uno que no está en su lista | Cuando lo instalas |
| Lo que cuenta cada reporte de malware que encontró, hasta 8 | OSV | Solo cuando encuentra malware. Va el número del reporte, no el nombre del paquete |
| Cada paquete que yarn 1 necesita, también las dependencias | El registro público de npm, a través del filtro | Mientras corre yarn 1 en una Terminal con npm-guard. Son los mismos que yarn pediría sin el filtro |
| Los nombres y versiones de los paquetes de un repositorio que analizas, y el dominio principal | OSV y el registro de ese dominio | Cuando analizas un repositorio |
| El repositorio que analizas, y las dependencias si pides instalarlas | Su servidor y el de cada paquete, por tu conexión; el servidor ve tu dirección | Cuando analizas un repositorio |
| Lo que trae la receta del sandbox y su imagen base | Debian, python.org, nodejs.org, registry.npmjs.org, github.com y docker.io | Cuando se arma la imagen del sandbox: la primera vez, o si una versión nueva cambia lo que va dentro |
| Si hay listas de dominios nuevas | GitHub, con el `git fetch` de la búsqueda de versiones | Cada 6 horas |
| El manifiesto y las listas de dominios nuevas que actualizas | GitHub (`api.github.com` y `raw.githubusercontent.com`) | Cuando pulsas «Actualizar» o «Actualizar ahora» en «Protecciones › Listas» |
| El instalador de Apple container, cuando lo pides desde Ajustes | github.com | Al pulsar «Descargar…» |
| El kernel de Linux de Apple container, si no lo tiene | github.com, del proyecto Kata Containers, que es el que Apple recomienda | La primera vez que se arma la imagen del sandbox |
| La imagen de la máquina virtual de Colima, si no está en caché | Su origen público | La primera vez que Colima crea una máquina |
| Qué piden los paquetes que tú permitiste, como `esbuild` | El registro de npm | Cuando instalas un proyecto, si no lo sabe ya |
| Lo que publican los paquetes permitidos que tienen scripts, y lo que usan, para compararlos y correr esa copia | El registro público de npm | Con yarn 1, después de instalar en una Terminal con npm-guard |

**También sale el nombre de un paquete privado, si lo escribes en la orden:** npm-guard pregunta por todos los que nombras, en
el registro público de npm y en OSV. Los que un proyecto trae de otro registro no se mandan cuando lo instalas sin nombrarlos.

Lo que encuentra en tu Mac no se le manda a nadie.

## Dónde queda cada cosa

| Qué | Dónde | Quién lo puede cambiar |
|---|---|---|
| El programa, las dos apps y tu lista | `/Library/Application Support/MacCodeGuard/` | Solo el administrador |
| Las listas de dominios actualizadas, y cuándo se aplicaron | `etc/lists/` y `etc/lists.json`, dentro de la carpeta anterior | Solo el administrador |
| Los tres agentes de arranque | `/Library/LaunchAgents/dev.maccodeguard.*.plist` | Solo el administrador |
| Los dominios bloqueados | `/etc/hosts` | Solo el administrador |
| Los días de espera que elegiste | `/Library/Application Support/MacCodeGuard/etc/wait-days` | Solo el administrador |
| El registro, la línea base y las copias de tus archivos de inicio | `~/Library/Application Support/MacCodeGuard/` | Tú y tus programas |
| Cuándo se buscaron listas nuevas y cuáles hay | `lists-check.json`, dentro de la carpeta anterior | Tú y tus programas |
| Cómo está cada navegador, para «Recomendaciones». Guarda los nombres de tus perfiles, y no los de tus extensiones | `browsers.json`, dentro de la carpeta anterior | Tú y tus programas |
| Si se vigila tu navegador | `browser-watch`, dentro de la carpeta anterior | Tú y tus programas |
| Si npm-guard está encendido o apagado | `npm-guard-state`, dentro de la carpeta anterior | Tú y tus programas |
| Los proyectos en que confías, y los nuevos en que `node_modules` estaba vacío | `projects.json`, dentro de la carpeta anterior | Tú y tus programas |
| Lo que contestó el registro público de los paquetes que tú permitiste | `npm-answers.json`, ahí mismo | Tú y tus programas |
| Las copias de tus archivos antes de cada cambio de la instalación | `respaldos`, dentro de esa misma carpeta | Tú y tus programas |
| Qué protecciones puso mac-code-guard y qué había antes. Se queda al desinstalar si las dejas puestas | `protections.json`, en la misma carpeta que `respaldos` | Tú y tus programas |
| Lo compilado antes de instalar | `~/Library/Caches/mac-code-guard-build/` | Tú y tus programas |
| La línea que carga npm-guard | `~/.zshrc` | Tú y tus programas |
| Las protecciones de npm, pnpm, bun y yarn | `~/.npmrc`, `~/Library/Preferences/pnpm/config.yaml`, `~/.bunfig.toml` y `~/.yarnrc.yml` | Tú y tus programas |

El registro guarda hasta 90 días o 5 MB.
