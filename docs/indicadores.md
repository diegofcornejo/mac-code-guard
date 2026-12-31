# Indicadores

Las señales que busca mac-code-guard, de dónde salió cada una y qué tan segura es. El código tiene la mayoría en
`src/lib/indicators.zsh`. Las que son una forma están junto a la revisión que las usa: la del nombre del agente de arranque y
la de la marca en `/tmp`, en `src/lib/checks.zsh`; la de la línea de `~/.zshrc`, en `src/lib/rcfiles.py`; y las de las tareas
del editor, en `src/lib/tasks.py`.

**No abras nada de esta página.** Los dominios y las direcciones están escritos con corchetes, como `ejemplo[.]com`, para que
no se puedan abrir por error. No los visites, tampoco para probar.

Las fuentes se leyeron el 23 de diciembre de 2026. Los números entre corchetes, como [1], llevan a [Fuentes](#fuentes). Donde
dice «sin fuente pública», el código busca esa señal, pero no se encontró una página pública que la mencione.

## La campaña

«Contagious Interview» engaña a desarrolladores. Alguien se hace pasar por reclutador y pide clonar y correr un paquete de npm
como parte de una entrevista, o abrir un repositorio en VS Code, donde una tarea corre sola si la persona confía en la carpeta.
Microsoft la ve activa desde diciembre de 2022 [2]. Otra forma de entrar es una página que pide pegar un comando en la
Terminal, por ejemplo con la excusa de una actualización de macOS [6] [7].

Usa varios programas, y estos son los que busca mac-code-guard:

| Nombre | Qué es |
|---|---|
| EtherHiding | La forma de esconder en contratos de Ethereum la dirección que da las órdenes. Aquí le da nombre a la familia que llega con ella: un programa de control remoto en Node.js y una extensión falsa de Chrome [6] |
| BeaverTail | Roba datos y trae a InvisibleFerret [1]. Se busca el instalador falso que lo trae, no el programa que corre dentro de `node` |
| InvisibleFerret | Control remoto y robo de datos, en Python [1] [3] |

También roba contraseñas con cuadros falsos: Jamf describe uno que imita a Chrome y manda lo que la persona escribe [8]. Por
eso conviene saber [cuándo te pide la contraseña mac-code-guard](como-funciona.md#cuándo-te-pide-la-contraseña).

## Dominios

Se bloquean en `/etc/hosts`, y se buscan en las conexiones, los archivos de inicio y los contactos del navegador.

| Dominio | Para qué lo usa el atacante | Fuente |
|---|---|---|
| `rg-telemetry[.]sbs` | Dar órdenes al programa de control remoto | [5] [6] |
| `th-updates[.]sbs` | Dar órdenes a la extensión falsa | [5] [6] |
| `real-tumble[.]pro` | Entregaba el malware | [5] [6] |
| `businesshire[.]top` | Un sitio falso de reclutamiento | [1] |
| `nvidiasdk[.]fly[.]dev` | El servicio que entregaba el malware a ese sitio | [1] |

## Direcciones IP

**Compartidas.** El código las tiene como direcciones de los dominios de arriba, y no se encontró una fuente pública que las
mencione. Son de Cloudflare: están en los rangos que publica [9], y las comparten muchos sitios legítimos. Por eso una conexión
a una de ellas es un AVISO, menos si la abre un programa que corre código, como node, python o curl: entonces es una ALERTA.

| IPv4 | IPv6 |
|---|---|
| `172[.]67[.]202[.]187` | `2606[:]4700[:]3031[:][:]6815[:]5538` |
| `104[.]21[.]85[.]56` | `2606[:]4700[:]3034[:][:]ac43[:]cabb` |
| `104[.]21[.]13[.]29` | `2606[:]4700[:]3037[:][:]6815[:]d1d` |
| `172[.]67[.]132[.]122` | `2606[:]4700[:]3036[:][:]ac43[:]847a` |

A estas se suman las direcciones que tengan los dominios en cada revisión completa. Si Cloudflare no contesta, la revisión usa
las de la tabla y las que ya conocía. No avisa de eso, y puede terminar en «Todo limpio».

**Del atacante.** `172[.]86[.]93[.]139` es un servidor de BeaverTail e InvisibleFerret [1]. Que se sepa, nadie más lo
usa, así que cualquier conexión es una ALERTA.

## Extensiones del navegador

| Señal | Qué es | Fuente |
|---|---|---|
| Nombre `Google Drive Offline` | La extensión falsa. La de Google se llama Google Docs Offline | [6] [7] |

El malware la instala cambiando el archivo `Secure Preferences` de Chrome, sin pasar por la tienda [7]. Por eso una extensión
que no viene de la tienda llama la atención, aunque no sea esta:

- **En Chrome, Chromium, Brave y Edge es una ALERTA.** En Edge es un AVISO si dice que la instaló la persona, porque Edge tiene
  también su propia tienda.
- **En Arc, Vivaldi, Opera y Dia es un AVISO,** porque mac-code-guard no conoce las direcciones de sus tiendas. Ahí un ícono
  amarillo no quiere decir que no sea el malware.
- **En cualquiera, es un AVISO si dice ser parte del navegador** y no se puede comprobar.
- **En cualquiera, es una ALERTA si se cargó desde una carpeta,** si la impone una política, o si tiene el nombre de la tabla.

El navegador guarda en ese mismo archivo de dónde viene cada extensión, así que
[una bien hecha podría pasar por una de la tienda](como-funciona.md#lo-que-no-puede-hacer).

## Archivos y procesos

### La familia de EtherHiding

Sus archivos llevan nombres al azar. Por eso se buscan por su forma y su lugar, y no con una lista de nombres.

| Señal | Qué es | Fuente |
|---|---|---|
| Un programa en `~/Library/Caches/` con un nombre de solo números y letras de la «a» a la «f» | El programa de control remoto | [6] publica la carpeta y que el nombre es al azar |
| `~/Library/LaunchAgents/com.<esas mismas letras y números>.plist` | Lo que lo abre al iniciar la sesión | [6] |
| Una línea al final de `~/.zshrc`, después de mucho espacio vacío | Lo abre con cada Terminal | [6] publica la línea. El espacio vacío, sin fuente pública |
| `/tmp/<letras y números>flag` | La marca para no abrirse dos veces | [6] publica que hay una marca en `/tmp`. La forma del nombre, sin fuente pública |
| El centro de notificaciones detenido | Así no ves los avisos de macOS | [6] |
| `~/.local/bin/<letras y números>/bin/node` | Un Node.js propio | Sin fuente pública |

### BeaverTail e InvisibleFerret

| Señal | Qué es | Fuente |
|---|---|---|
| Paquete `com.nvidiahpc.pkg` y archivo `/var/tmp/nvidia.pkg` | Un instalador falso de NVIDIA, que trae BeaverTail | [1] |
| `~/.npc` | El comienzo de InvisibleFerret | [1] |
| `~/.myvars` | De ahí lee la contraseña robada. GitLab cree que quedó de sus pruebas | [1] |
| `~/.linvidia`, `~/.pyp` | Los usan sus versiones de Linux y de Windows. También se buscan en la Mac | [1] |
| `~/.n2`, con `pay`, `bow` y `mlip` | Están en la consulta que publica Microsoft para encontrar a InvisibleFerret y BeaverTail | [2] |
| `~/.npl`, `~/.sysinfo` | Están en la misma consulta | [2] |
| `~/.vscode/` con `mod.so` y `.mod`, `pad.so` y `pad0`, `brw.so` y `brw0`, o `mc.so` y `mc0` | InvisibleFerret compilado: la parte principal, el control remoto, el robo del navegador y el cambio de las billeteras | [3] |
| `~/Library/LaunchAgents/com.avatar.update.wake.plist` | Lo que abre a InvisibleFerret al iniciar la sesión | [4] [10] publican el nombre del archivo. La carpeta, sin fuente pública |

`~/.vscode` es una carpeta normal del editor. Solo cuentan esos archivos dentro de ella.

MITRE dice también que la campaña usó `/Library/LaunchAgents`, la carpeta de toda la Mac, para otro script [10]. No publica el
nombre de ese archivo.

## Lo que se vigila sin ser un indicador

Estas señales no son de una muestra concreta. Son formas de atacar que la campaña usa, o que serían útiles para cualquiera:

- un navegador abierto con opciones para controlarlo;
- una tarea del editor que corre sola al abrir una carpeta;
- un programa de arranque que corre node;
- un contacto del navegador con un sitio que termina en `.sbs`;
- un cambio en el proxy, el DNS, el acceso remoto o los certificados.

[Cómo funciona](como-funciona.md) explica cada una.

## Listas de dominios

Con ellas se mira a qué dominios se conecta el código de un repositorio. Las de fábrica están en `src/repos/data/`, y
usarlas no necesita internet. Si la persona actualiza una lista desde la ventana, la actualizada queda en `etc/lists/` de su
Mac y se usa en lugar de la de fábrica; `etc/lists.json` dice cuándo se aplicó cada una. Así funciona en
[Cómo funciona](como-funciona.md#las-listas-de-dominios).

| Lista | Qué tiene | De dónde sale | Quién la mantiene | Licencia |
|---|---|---|---|---|
| `known.txt` | Dominios de quien publicó malware en npm | Los reportes de malware de npm de [OSV](https://osv.dev), hasta el 31 de diciembre de 2026, elegidos uno por uno: ante la duda, un dominio quedó fuera. Los reúne [Malicious Packages](https://github.com/ossf/malicious-packages), de OpenSSF | A mano | Apache 2.0 |
| `pass_through.txt` | Servicios legítimos que el malware usa para recibir lo que roba o guardar su código, como `webhook[.]site` | Escrita a mano | A mano | Es propia |
| `suffixes.txt` | Terminaciones bajo las que cualquiera registra un dominio, como `.com` o `.co.uk` | La parte ICANN de la [Public Suffix List](https://publicsuffix.org) | El Action diario | MPL 2.0 |
| `shared_hosting.txt` | Alojamientos que dan un nombre a cualquiera, como `vercel.app` | La parte privada de la misma lista | El Action diario | MPL 2.0 |
| `rdap.txt` | A quién se le pregunta desde cuándo existe un dominio, según su terminación | La [lista de IANA](https://data.iana.org/rdap/dns.json), sin los servidores que solo responden sin cifrar | El Action diario | CC0 1.0 |

**El Action diario** (`.github/workflows/lists.yml`) corre una vez al día y también a mano. Con
`tools/update-domains.py`, sin `--osv`, escribe otra vez las tres listas públicas, y si cambian las guarda en un commit que
dice qué listas cambiaron y no mezcla otros archivos. No toca `known.txt` ni `pass_through.txt`. Después corre
`tools/lists-manifest.py`, que escribe `src/repos/data/lists.json`: por lista, su huella SHA-256, la cantidad de entradas,
la fecha de su contenido y la versión de su fuente si la tiene. La ventana usa ese manifiesto para saber si hay listas
nuevas. Una prueba comprueba que coincide con los archivos; si una persona cambia una lista curada y se olvida de correrlo,
la prueba falla y el Action lo corrige en el siguiente commit. Para `known.txt`, el Action corre además la búsqueda de OSV y
abre o actualiza un issue con los dominios candidatos, para que una persona los pase a `known.txt` o a
`tools/osv-left-out.txt`.

**No todo lo que nombra un reporte es de un atacante.** Un dominio en `known.txt` hace que mac-code-guard diga «No lo clones (recomendación)».
Por eso, cuando hubo duda, quedó fuera. No están:

- los servicios que usa cualquiera, y los alojamientos compartidos;
- los de quien prueba la seguridad de otros, o parece hacerlo;
- los que alguien volvió a registrar después del reporte: hoy pueden ser de otra persona;
- la página o el servidor de quien hizo el paquete, si también los puede usar código normal;
- los que el reporte no deja claro de quién son.

Los que quedaron fuera están en `tools/osv-left-out.txt`. Estar ahí no quiere decir nada malo de ellos.

**Para actualizarlas a mano,** corre esto en el repositorio y mira qué cambió con `git diff`:

```zsh
/usr/bin/python3 -I -B tools/update-domains.py --osv
/usr/bin/python3 -I -B tools/lists-manifest.py
```

La primera orden escribe otra vez las tres listas públicas. De OSV baja unos 230 MB y solo muestra los dominios que nadie
revisó: quien los revisa pone cada uno en `known.txt` o en `tools/osv-left-out.txt`. Sin `--osv` no baja los reportes. La
segunda escribe el manifiesto de las cinco; hay que correrla también al cambiar `known.txt` o `pass_through.txt`, para que
`lists.json` y las listas vayan en el mismo commit.

## Solo como referencia

El código **no busca** lo que sigue. Está aquí para quien tenga que investigar una Mac.

**Otros dominios y direcciones:**

| Dirección | Qué es | Fuente |
|---|---|---|
| `188[.]43[.]33[.]250` | Una dirección desde la que se conectaba el atacante | [1] |

**Contratos de Ethereum** con esas direcciones escondidas [5] [6]:

| Contrato | Para qué |
|---|---|
| `0x2acA749b59529f5CBCd6fbd34B35b1A546713dF6` | El programa de control remoto |
| `0x85a6d913aaC80286f01Fa082ef0B96C188673043` | La extensión |

**Huellas SHA-256:**

| Archivo | SHA-256 | Fuente |
|---|---|---|
| Programa de control remoto en Node.js, 1.0.3 | `529815d365a8ec8da165f3993ada3ad452381b56c736cd25cdf328968b4ab795` | [6] |
| Ladrón de datos | `7eca7aef8dcc46f15349509ac3dff8c0a71295c233787872c3842e058f9d7c50` | [6] |
| Extensión falsa | `370a5ae7f91291559ce514f44c50430dd2c35ed866bedcf6ac5f4f896259fbed` | [6] |
| `nvidia.pkg` | `05ae07783d30b37aa5f0ffff86adde57d0d497fe915537a3fc010230b54e1ee8` | [1] |
| Script `preinstall` de ese paquete | `247fdba5fbfd076d9c530d937406aa097d6794b9af26bfc64bf6ea765ed51a50` | [1] |
| `downx64.sh` | `65665c3faba4fbfed12488e945306b10131afb9d3ad928accdcef75e0945a086` | [1] |
| BeaverTail, `x64nvidia` | `25c9fc5c5564a74430b92cb658d43e441dee1b3c0f692dc2571ac2918efa9a52` | [1] |
| InvisibleFerret, `payuniversal2` | `eba9fdb2f077f9a3e14cf428162b967b5e6c189db19c33c5b11601efcd02b3d3` | [1] |

## Fuentes

Todas se leyeron el 23 de diciembre de 2026.

1. GitLab Threat Intelligence, 17 de septiembre de 2025:
   [BeaverTail Variant Distributed via Malicious Repositories and ClickFix Lure](https://gitlab-com.gitlab.io/gl-security/security-tech-notes/threat-intelligence-tech-notes/north-korean-malware-sept-2025/).
2. Microsoft, 11 de marzo de 2026:
   [Contagious Interview: Malware delivered through fake developer job interviews](https://www.microsoft.com/en-us/security/blog/2026/03/11/contagious-interview-malware-delivered-through-fake-developer-job-interviews/).
3. Trend Micro, 22 de mayo de 2026:
   [Analyzing Void Dokkaebi's Cython-Compiled InvisibleFerret Malware](https://www.trendaisecurity.com/en-us/resources-insights/trendai-security-blog/analyzing-void-dokkaebi-invisibleferret-malware).
4. Zscaler ThreatLabz, 4 de noviembre de 2024:
   [From Pyongyang to Your Payroll](https://www.zscaler.com/blogs/security-research/pyongyang-your-payroll-rise-north-korean-remote-workers-west).
5. GBHackers, 31 de julio de 2026:
   [ClickFix Campaign Uses EtherHiding](https://gbhackers.com/clickfix-campaign-uses-etherhiding/).
6. Cyber Security News, 31 de julio de 2026:
   [North Korean EtherHiding Campaign Targets Crypto Wallets and Developer Credentials](https://cybersecuritynews.com/north-korean-etherhiding-campaign/).
7. BreachRoad, 2 de agosto de 2026:
   [DPRK on macOS: ClickFix, EtherHiding and 157 targeted wallets](https://breachroad.com/en/blog/dprk-macos-clickfix-etherhiding-malware/).
8. Jamf Threat Labs, 25 de noviembre de 2025:
   [FlexibleFerret malware continues to strike](https://www.jamf.com/blog/flexibleferret-malware-continues-to-adapt/).
9. Cloudflare, actualizado el 28 de septiembre de 2023:
   [IP Ranges](https://www.cloudflare.com/ips/).
10. MITRE ATT&CK, T1543.001:
    [Launch Agent](https://attack.mitre.org/techniques/T1543/001/).

Las fuentes 5, 6 y 7 cuentan una investigación de AllSecure, «ClickFix, EtherHiding & a DPRK Wallet Trail», del 29 de julio
de 2026. No se pudo leer el original, así que lo que viene de ellas es de segunda mano. AllSecure atribuye la familia de
EtherHiding al mismo grupo de «Contagious Interview», sin darlo por confirmado.
