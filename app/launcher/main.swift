// La única app con Acceso total al disco. Corre la vigilancia y se queda como su proceso padre, porque así
// la vigilancia tiene el mismo permiso.
//
// Cualquier programa puede abrirla como quiera. Por eso lo que corre está escrito aquí, y no depende de sus
// argumentos, de sus variables de entorno ni de nada más que haya dejado quien la abrió.
//
// Cuando la vigilancia termina, sale con el mismo código. launchd la vuelve a abrir.

import Darwin

let script = "/Library/Application Support/MacCodeGuard/mac-code-guard.zsh"

func fail(_ reason: String) -> Never {
  fputs("MacCodeGuard no pudo abrir la vigilancia: \(reason)\n", stderr)
  exit(1)
}

func check(_ error: Int32) { if error != 0 { fail(String(cString: strerror(error))) } }

func cStrings(_ list: [String]) -> [UnsafeMutablePointer<CChar>?] { list.map { strdup($0) } + [nil] }

// Lo primero: si un proceso falla, su puerto de excepciones de Mach puede recibir el control de él. Se heredan, así que
// quien abrió la lanzadora pudo dejarle los suyos. Se quitan los de todos los tipos que hay, del 1 al último.
let everyType = exception_mask_t(1 << EXC_TYPES_COUNT) - 2
let cleared = task_set_exception_ports(mach_task_self_, everyType, mach_port_t(MACH_PORT_NULL), EXCEPTION_DEFAULT, 0)
if cleared != KERN_SUCCESS { fail(String(cString: mach_error_string(cleared))) }

// Desde aquí estas señales esperan a que sigwait las pida, así que ninguna se pierde, ni siquiera antes de que
// exista la vigilancia. La función vacía es porque quien abrió la lanzadora pudo dejarlas ignoradas, y esas no esperan.
var awaited = sigset_t(), all = sigset_t(), none = sigset_t()
sigfillset(&all)
sigemptyset(&none)
sigemptyset(&awaited)
let numbers = [SIGTERM, SIGINT, SIGHUP, SIGCHLD]  // la última dice que la vigilancia terminó
for number in numbers { sigaddset(&awaited, number) }
sigprocmask(SIG_SETMASK, &awaited, nil)
for number in numbers { signal(number) { _ in } }

// El entorno de la vigilancia: nada más que esto, y nada sale del de la lanzadora.
guard let user = getpwuid(getuid()) else { fail("macOS no dice de quién es la sesión") }
let temporary = UnsafeMutablePointer<CChar>.allocate(capacity: Int(PATH_MAX))
let size = confstr(_CS_DARWIN_USER_TEMP_DIR, temporary, Int(PATH_MAX))  // si no cabe, responde cuánto necesita
if size == 0 || size > Int(PATH_MAX) { fail("macOS no dice cuál es la carpeta temporal") }
let environment = [
  "PATH=/usr/bin:/bin:/usr/sbin:/sbin",
  "HOME=" + String(cString: user.pointee.pw_dir),
  "USER=" + String(cString: user.pointee.pw_name),
  "LANG=es_ES.UTF-8",
  "TMPDIR=" + String(cString: temporary),
]

// Hereda solo las salidas. Ninguna señal empieza ignorada ni bloqueada: si ignorara SIGTERM, seguiría corriendo
// sin la lanzadora. Se queda en el mismo grupo, para que launchd la termine si la lanzadora muere de golpe.
var files: posix_spawn_file_actions_t?
check(posix_spawn_file_actions_init(&files))
check(posix_spawn_file_actions_addchdir_np(&files, "/"))
check(posix_spawn_file_actions_addopen(&files, 0, "/dev/null", O_RDONLY, 0))
check(posix_spawn_file_actions_addinherit_np(&files, 1))
check(posix_spawn_file_actions_addinherit_np(&files, 2))
var attributes: posix_spawnattr_t?
check(posix_spawnattr_init(&attributes))
check(posix_spawnattr_setsigdefault(&attributes, &all))
check(posix_spawnattr_setsigmask(&attributes, &none))
let flags = POSIX_SPAWN_CLOEXEC_DEFAULT | POSIX_SPAWN_SETSIGDEF | POSIX_SPAWN_SETSIGMASK
check(posix_spawnattr_setflags(&attributes, Int16(flags)))

var child: pid_t = 0
let arguments = cStrings(["/bin/zsh", "-f", script, "--watch"])
check(posix_spawn(&child, "/bin/zsh", &files, &attributes, arguments, cStrings(environment)))

while true {
  var number: Int32 = 0, status: Int32 = 0
  sigwait(&awaited, &number)
  if number != SIGCHLD {
    kill(child, number)
  } else if waitpid(child, &status, WNOHANG) == child {
    let killer = status & 0x7f  // la señal que la terminó, o 0 si terminó sola
    exit(killer == 0 ? status >> 8 & 0xff : 128 + killer)
  }
}
