// Lo que la app corre: siempre programas de la carpeta instalada, por su ruta completa y con un entorno propio. Lo que
// viene de la persona o de un archivo va como argumento, nunca dentro de una orden. La app no escribe en la carpeta de
// datos: se lo pide a esos programas.

import Foundation

// La app instalada no recibe rutas de nadie, porque cualquier programa puede abrirla con los argumentos y las variables
// que quiera. Para probarla, install/build.zsh --test-root compila otra, con otro identificador y esta ruta cambiada.
let testRoot = ""
let inTestApp = "La app de prueba no cambia nada."

// --- Lugares ---

struct Place: Equatable {
  let code: String    // la carpeta instalada, que solo root puede cambiar
  let data: String
  let home: String
  let hosts: String
  let applications: [String]  // donde se instalan las apps
  let environment: [String: String]

  init(testRoot: String) {
    let folder = "/Library/Application Support/MacCodeGuard"
    let isTest = !testRoot.isEmpty
    home = isTest ? testRoot + "/home" : String(cString: getpwuid(getuid()).pointee.pw_dir)
    code = (isTest ? testRoot + "/root" : "") + folder
    data = home + folder
    hosts = (isTest ? testRoot + "/root" : "") + "/etc/hosts"
    applications = [(isTest ? testRoot + "/root" : "") + "/Applications", home + "/Applications"]
    var environment = ["PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": home, "LANG": "es_ES.UTF-8"]
    if isTest { environment.merge(["MACGUARD_TEST_ROOT": testRoot, "PYTHON": Place.python(in: code)]) { $1 } }
    self.environment = environment
  }

  /// Lo que abre la Terminal para desinstalar. Solo root lo puede cambiar.
  var uninstaller: String { code + "/install/uninstall.command" }
  /// Y para instalar una versión nueva.
  var updater: String { code + "/install/update.command" }

  /// Se mira cada vez: la app sigue abierta cuando una actualización de las Command Line Tools se lleva el de antes.
  var python: String { Place.python(in: code) }

  /// El que revisó la instalación o, si ya no se puede correr, el de la misma carpeta de Apple. Como en common.zsh.
  private static func python(in code: String) -> String {
    let data = readContents(code + "/etc/python", limit: 1024).data
    let saved = data.map { String(decoding: $0, as: UTF8.self).trimmingCharacters(in: .newlines) } ?? ""
    var info = stat()
    let canRun = saved.hasPrefix("/") && stat(saved, &info) == 0 && info.st_mode & S_IFMT == S_IFREG
      && access(saved, X_OK) == 0
    return canRun ? saved : "/Library/Developer/CommandLineTools/usr/bin/python3"
  }

  var build: Build {
    func read(_ name: String) -> Contents { readContents("\(code)/\(name)", limit: 64) }
    return Build(version: read("VERSION"), commit: read("COMMIT"))
  }

  /// Los días que eligió la persona, como los lee wait_days.py: sin el archivo son 7. nil: está dañado.
  var waitDays: Int? {
    switch readContents(code + "/etc/wait-days", limit: 1024) {
    case .missing: return 7
    case .unreadable: return nil
    case .data(let data): return waitChoices.first { Data("\($0)\n".utf8) == data }
    }
  }

  var wait: Wait {
    // Primero el número: si alguien lo cambia entre los dos, uno viejo parece nuevo y queda sin ✓, y no al revés.
    let days = waitDays, times = stamp(code + "/etc/wait-days")
    guard times.count > 4 else { return Wait(days: days) }
    return Wait(days: days, changed: Date(timeIntervalSince1970: Double(times[3]) + Double(times[4]) / 1e9))
  }
}

// --- Pedidos ---

enum Order: Equatable {
  case check
  case finishInstall  // revisa todo y, si no queda nada por confirmar, guarda la línea base
  case checkUpdate
  case review(key: String, digest: String, state: EventState)  // con lo que estaba en pantalla
  case clear, export(String)
  case forgetShowIcon, forgetShowWindow
  case list, validate(ListChange)
  case projects, forget(String)  // en los que confía la persona. Con la ruta, como está en la lista
  case updateWait(was: Int)  // lleva el número nuevo a los archivos de la persona. `was`: los días de antes
  case sandbox, prepareSandbox, installSandbox, setSandboxEngine(String)
  case analyzeRepo(String, Bool, Bool)  // dirección, si instala dependencias y si revisa el código de los paquetes
  case cloneRepo(address: String, branch: String, commit: String, parent: String)
  case removeReport(String)
  case updatePrepare(String)
  case updateFinish(String)
  case setClonePrompt(Bool)
  case npmGuardState, setNpmGuard(Bool)
  case browserWatch, setBrowserWatch(Bool)  // si se vigila tu navegador. No pide contraseña de administrador
  case addOwner(String, String)
  case removeOwner(String, String)
  case setAgent(String, Bool)
  case listsInfo
  case listsSearch(String)  // lo que escribió la persona: lists_info.py lo lee como dominio
  case allowScriptsAdd(String), allowScriptsRemove(String)  // un paquete, como «sharp» o «sharp@1.2.3»
  case listsPrepare(String)  // la lista a actualizar, o «» para las cinco
  case listsApply(String)  // la carpeta que preparó list_update.py

  /// Lo que se dice si no se pudo.
  var failure: String {
    switch self {
    case .check: return "No se pudo pedir la revisión"
    case .finishInstall: return "No se terminó la instalación"
    case .checkUpdate: return "No se pudo buscar si hay una versión nueva"
    case .review: return "No se marcó como revisada"
    case .clear: return "No se borró el registro"
    case .export: return "No se exportó el registro"
    case .forgetShowIcon, .forgetShowWindow: return "No se pudo quitar el pedido"
    case .list: return "No se pudo leer la lista"
    case .validate: return "No se cambió nada"
    case .projects: return "No se pudo leer la lista"
    case .forget: return "No se quitó el proyecto"
    case .updateWait: return "Se guardó el número, pero falta algo por hacer"
    case .sandbox: return "No se pudo revisar el sandbox"
    case .prepareSandbox: return "No se preparó la imagen del sandbox"
    case .installSandbox: return "No se instaló Apple container"
    case .setSandboxEngine: return "No se pudo cambiar el motor del sandbox"
    case .analyzeRepo: return "No se pudo analizar el repositorio"
    case .cloneRepo: return "No se pudo clonar el repositorio"
    case .removeReport: return "No se pudo quitar el análisis"
    case .updatePrepare: return "No se pudo preparar la actualización"
    case .updateFinish: return "La actualización quedó instalada, pero no se terminó de configurar"
    case .setClonePrompt: return "No se pudo cambiar la pregunta al clonar"
    case .npmGuardState: return "No se pudo leer el estado de npm-guard"
    case .setNpmGuard: return "No se pudo cambiar el estado de npm-guard"
    case .browserWatch: return "No se pudo leer si se vigilan tus navegadores"
    case .setBrowserWatch: return "No se pudo cambiar la vigilancia de tu navegador"
    case .addOwner: return "No se agregó el dueño"
    case .removeOwner: return "No se quitó el dueño"
    case .setAgent: return "No se pudo cambiar el aviso del agente"
    case .listsInfo: return "No se pudieron leer las listas"
    case .listsSearch: return "No se pudo buscar en las listas"
    case .allowScriptsAdd: return "No se agregó el permiso"
    case .allowScriptsRemove: return "No se quitó el permiso"
    case .listsPrepare: return "No se pudo preparar la actualización de las listas"
    case .listsApply: return "No se aplicaron las listas"
    }
  }
}

extension Place {
  func words(for order: Order) -> [String] {
    let guardian = ["/bin/zsh", "-f", code + "/mac-code-guard.zsh"]
    func library(_ program: String) -> [String] { [python, "-I", "-B", "\(code)/lib/\(program)"] }
    let events = library("events.py") + [data], npmGuard = [python, "-I", "-B", code + "/npm-guard/npm-guard.py", "npm"]
    switch order {
    case .check: return guardian + ["--request", "check"]
    case .finishInstall: return guardian + ["--finish-install"]
    case .checkUpdate: return ["/bin/zsh", "-f", code + "/check-update.zsh", "--force"]
    case .list: return guardian + ["--list", "--json"]
    case .review(let key, let digest, let state): return events + ["review", key, digest, state.rawValue]
    case .clear: return events + ["clear"]
    case .export(let path): return events + ["export", path]
    case .forgetShowIcon: return library("store.py") + [data, "remove", "request-show-icon"]
    case .forgetShowWindow: return library("store.py") + [data, "remove", "request-show-window"]
    case .validate(let change):
      // own_list.py necesita los indicadores, y solo zsh los sabe leer.
      return ["/bin/zsh", "-f", "-c", "source \"$1\" && exec \"${@:2}\"", "zsh", code + "/lib/indicators.zsh"]
        + library("own_list.py") + [code + "/etc/own-list", hosts, "check"] + change.words + [home]
    case .projects: return npmGuard + ["--projects", "--json"]
    case .forget(let path): return npmGuard + ["--forget", path]
    case .updateWait(let was): return guardian + ["--update-wait", "\(was)"]
    case .sandbox: return [python, "-I", "-B", code + "/repos/sandbox_info.py", "state"]
    case .prepareSandbox: return [python, "-I", "-B", code + "/repos/sandbox_info.py", "prepare"]
    case .installSandbox: return [python, "-I", "-B", code + "/repos/apple_installer.py", "install"]
    case .setSandboxEngine(let engine):
      return [python, "-I", "-B", code + "/repos/sandbox_info.py", "engine", engine]
    case .analyzeRepo(let address, let install, let packageCode):
      return [python, "-I", "-B", code + "/repos/analyze.py", address]
        + (install ? ["--install"] : []) + (packageCode ? ["--review-package-code"] : []) + ["--json"]
    case .cloneRepo(let address, let branch, let commit, let parent):
      return [python, "-I", "-B", code + "/repos/clone_repo.py", address, branch, commit, parent]
    case .removeReport(let id):
      return [python, "-I", "-B", code + "/repos/repo_history.py", "remove", id]
    case .updatePrepare(let version):
      return [python, "-I", "-B", code + "/repos/update_install.py", "prepare", version]
    case .updateFinish(let version):
      return [python, "-I", "-B", code + "/repos/update_install.py", "finish", version]
    case .setClonePrompt(let on):
      return [python, "-I", "-B", code + "/repos/clone_guard.py", on ? "enable" : "disable"]
    case .browserWatch: return library("browser_watch.py") + ["state"]
    case .npmGuardState: return library("npm_guard_state.py") + ["state"]
    case .setNpmGuard(let on): return library("npm_guard_state.py") + [on ? "enable" : "disable"]
    case .setBrowserWatch(let on): return library("browser_watch.py") + [on ? "enable" : "disable"]
    case .addOwner(let server, let owner):
      return [python, "-I", "-B", code + "/repos/clone_guard.py", "trust", server, owner]
    case .removeOwner(let server, let owner):
      return [python, "-I", "-B", code + "/repos/clone_guard.py", "untrust", server, owner]
    case .setAgent(let id, let on):
      return [python, "-I", "-B", code + "/repos/clone_guard.py", on ? "agent-enable" : "agent-disable", id]
    case .listsInfo: return library("lists_info.py") + ["info", "--data", data]
    case .listsSearch(let query): return library("lists_info.py") + ["search", query]
    case .allowScriptsAdd(let name): return npmGuard + ["--permit", name]
    case .allowScriptsRemove(let name): return npmGuard + ["--unpermit", name]
    case .listsPrepare(let name): return library("list_update.py") + ["prepare"] + (name.isEmpty ? [] : [name])
    case .listsApply(let stage): return ["/bin/zsh", "-f", code + "/apply-lists.zsh", stage]
    }
  }
}

/// Deja a la app solo con las variables de `place` y las que macOS usa para sus servicios. Quien la abrió pudo poner
/// otras, y las hereda hasta el shell que corre own-list.zsh como administrador.
func cleanEnvironment(_ place: Place) {
  let system = ProcessInfo.processInfo.environment.filter { $0.key.hasPrefix("XPC_") || $0.key.hasPrefix("__CF") }
  environ[0] = nil
  for (name, value) in system.merging(place.environment, uniquingKeysWith: { $1 }) { setenv(name, value, 1) }
}

// --- Correr un programa ---

let notStarted: Int32 = -1
let tookTooLong: Int32 = -2
let unknownEnd: Int32 = -3  // macOS no dijo cómo terminó: no se puede dar por hecho

struct Outcome: Equatable {
  var code: Int32
  var output: String
  var error: String
}

/// Empieza un programa en la carpeta /, sin entrada y solo con esas variables. nil si no se pudo.
///
/// Process no sirve: cambia la forma de escribir las tildes de los argumentos. Los programas comparan bytes, y no
/// recibirían el nombre que la persona vio.
private func spawn(_ words: [String], _ environment: [String: String], output: Pipe, error: Pipe) -> pid_t? {
  var files: posix_spawn_file_actions_t?, options: posix_spawnattr_t?
  posix_spawn_file_actions_init(&files)
  posix_spawnattr_init(&options)
  defer {
    posix_spawn_file_actions_destroy(&files)
    posix_spawnattr_destroy(&options)
  }
  posix_spawn_file_actions_addopen(&files, 0, "/dev/null", O_RDONLY, 0)
  posix_spawn_file_actions_adddup2(&files, output.fileHandleForWriting.fileDescriptor, 1)
  posix_spawn_file_actions_adddup2(&files, error.fileHandleForWriting.fileDescriptor, 2)
  posix_spawn_file_actions_addchdir_np(&files, "/")
  // Los hilos de la app tienen señales bloqueadas, y el programa las heredaría así.
  var none = sigset_t(), all = sigset_t()
  sigemptyset(&none)
  sigfillset(&all)
  posix_spawnattr_setsigmask(&options, &none)
  posix_spawnattr_setsigdefault(&options, &all)
  let flags = POSIX_SPAWN_CLOEXEC_DEFAULT | POSIX_SPAWN_SETSIGMASK | POSIX_SPAWN_SETSIGDEF
  posix_spawnattr_setflags(&options, Int16(flags))

  let arguments = words.map { strdup($0) }, variables = environment.map { strdup("\($0)=\($1)") }
  defer { (arguments + variables).forEach { free($0) } }
  var process: pid_t = 0
  return posix_spawn(&process, words[0], &files, &options, arguments + [nil], variables + [nil]) == 0 ? process : nil
}

/// Si la persona puede usar `sudo`, como lo mira install/shared.zsh. Si no se puede saber, no.
func isAdministrator() -> Bool {
  guard let person = getpwuid(getuid())?.pointee, let admin = getgrnam("admin")?.pointee.gr_gid else { return false }
  var groups = Array(repeating: Int32(-1), count: 256), count = Int32(groups.count)
  _ = getgrouplist(person.pw_name, Int32(bitPattern: person.pw_gid), &groups, &count)
  return groups.contains(Int32(bitPattern: admin))
}

/// Espera a que termine, así que no se llama desde el hilo principal. `limit` son segundos: events.py espera su turno
/// hasta 10. `ending` es la señal con la que se termina uno que se pasa; solo las pruebas la cambian.
func run(_ words: [String], environment: [String: String], limit: Double = 30, ending: Int32 = SIGKILL) -> Outcome {
  let pipes = [Pipe(), Pipe()], ended = DispatchSemaphore(value: 0), reading = DispatchGroup()
  let started = spawn(words, environment, output: pipes[0], error: pipes[1])
  for pipe in pipes { try? pipe.fileHandleForWriting.close() }  // así la lectura termina cuando termina el programa
  guard let process = started else { return Outcome(code: notStarted, output: "", error: "") }

  // Las dos a la vez: si una se llena y nadie la lee, el programa no termina.
  var texts = ["", ""]
  let turn = NSLock()
  for (index, pipe) in pipes.enumerated() {
    DispatchQueue.global().async(group: reading) {
      let text = String(decoding: (try? pipe.fileHandleForReading.readToEnd()) ?? Data(), as: UTF8.self)
      turn.withLock { texts[index] = text }
    }
  }
  var status: Int32?  // nil: no se sabe cómo terminó
  DispatchQueue.global().async {
    var found: Int32 = 0, answer: pid_t
    repeat { answer = waitpid(process, &found, 0) } while answer < 0 && errno == EINTR
    if answer == process { turn.withLock { status = found } }
    ended.signal()
  }
  let late = ended.wait(timeout: .now() + limit) == .timedOut
  if late {
    kill(process, ending)
    _ = ended.wait(timeout: .now() + 2)  // uno detenido dentro del sistema no termina ni así
  }
  _ = reading.wait(timeout: .now() + 2)
  return turn.withLock {
    Outcome(code: late ? tookTooLong : status.map(exitCode) ?? unknownEnd, output: texts[0], error: texts[1])
  }
}

/// Como en el shell: el código con el que salió, o 128 más la señal que lo terminó.
private func exitCode(_ status: Int32) -> Int32 {
  let signal = status & 0x7f
  return signal == 0 ? status >> 8 & 0xff : 128 + signal
}

/// Por qué no se pudo, para la persona. nil si salió bien.
func problem(_ order: Order, _ outcome: Outcome) -> String? {
  let reinstall = "Vuelve a instalar mac-code-guard."
  let text = outcome.error.isEmpty ? outcome.output : outcome.error
  let said = visible(text.trimmingCharacters(in: .whitespacesAndNewlines))
  switch (order, outcome.code) {
  case (_, 0): return nil
  case (_, notStarted): return "Falta el programa que lo hace. \(reinstall)"
  case (.updateWait(let was), tookTooLong), (.updateWait(let was), unknownEnd):
    // Elegir otra vez el mismo número no hace nada.
    return (outcome.code == tookTooLong ? "No respondió a tiempo." : "No se sabe si se hizo.")
      + " Abre una Terminal y escribe «mac-code-guard --update-wait \(was)»."
  case (_, tookTooLong): return "No respondió a tiempo. Vuelve a intentarlo."
  case (_, unknownEnd): return "No se sabe si se hizo. Vuelve a intentarlo."
  // Lo que imprime es para la Terminal: aquí va lo mismo, con lo que hay en la ventana.
  case (.finishInstall, 3):
    return "Hay una alerta que sigue abierta. Marcarla como revisada no siempre alcanza: búscala en «Registro» y haz lo que "
      + "dice."
  case (.finishInstall, 4): return "Apareció un aviso que falta confirmar. Míralo en «Registro»."
  case (.finishInstall, _):
    return "Algo no se pudo revisar o guardar. En «Registro» dice qué fue y qué hacer. Después, vuelve a intentarlo."
  case (.review, 1): return "Lo que viste cambió o ya no está. Míralo otra vez en el registro."
  case (.analyzeRepo, 1), (.analyzeRepo, 2): return nil  // hay informe: la conclusión va en él
  case (.projects, 1) where outcome.error.isEmpty: return "npm-guard va a preguntar en todos tus proyectos."
  case (.forget, 1): return "Ese proyecto ya no está en la lista, o la lista no se pudo cambiar. Mírala otra vez."
  case (.projects, _), (.forget, _): return reinstall  // falló npm-guard.py: lo que dice Python no es para la persona
  case (.export(let path), _) where said.contains(path): return "No se puede guardar ahí. Prueba en otra carpeta."
  case (.review, _), (.clear, _), (.export, _), (.forgetShowIcon, _), (.forgetShowWindow, _):
    let reason = said.replacingOccurrences(of: #"^(events|store)\.py: "#, with: "", options: .regularExpression)
    guard !reason.isEmpty else { return reinstall }
    return "El motivo: «\(oneLine(reason, 600))». Si nombra un archivo, quítalo de «~/Library/Application Support/"
      + "MacCodeGuard» y vuelve a intentarlo."
  case (.updateWait, 1) where !said.isEmpty:  // una línea por archivo, con lo que hay que poner a mano
    return said.split(separator: "\n").map { oneLine(String($0), 600) }.filter { !$0.isEmpty }.prefix(8)
      .joined(separator: "\n")
  case (.prepareSandbox, _): return "No se pudo preparar la imagen del sandbox. Comprueba que el motor funcione."
  case (.updatePrepare, _), (.updateFinish, _):
    return nil  // el programa ya dijo si se pudo y por qué
  case (.setSandboxEngine, _): return "No se pudo cambiar el motor del sandbox."
  case (.installSandbox, _):
    return "No se pudo instalar Apple container. Comprueba la conexión y vuelve a intentarlo."
  case (.sandbox, _): return "No se pudo revisar el sandbox. Vuelve a intentarlo."
  case (.analyzeRepo, _): return said.isEmpty ? reinstall : said
  case (.cloneRepo, _): return "No se pudo clonar el repositorio."
  case (.removeReport, _): return "No se pudo quitar el análisis."
  case (.setClonePrompt, _): return "No se pudo cambiar la pregunta al clonar."
  case (.npmGuardState, _): return "No se pudo leer el estado de npm-guard. \(reinstall)"
  case (.setNpmGuard, _): return "No se pudo guardar el cambio de npm-guard. Vuelve a intentarlo."
  case (.browserWatch, _): return "No se pudo leer si se vigilan tus navegadores. \(reinstall)"
  case (.setBrowserWatch, _):
    // browser_watch.py dice en una línea por qué no se pudo, y es para la persona. Lo que diga Python, no.
    let mark = "browser_watch.py: ", reason = said.hasPrefix(mark) ? String(said.dropFirst(mark.count)) : ""
    if reason.isEmpty {
      return "No se pudo cambiar la vigilancia de tu navegador." + (said.isEmpty ? "" : " \(reinstall)")
    }
    return "No se pudo cambiar la vigilancia de tu navegador: «\(oneLine(reason, 600))»."
  case (.addOwner, _): return "No se agregó el dueño."
  case (.removeOwner, _): return "No se quitó el dueño."
  case (.setAgent, _): return "No se pudo cambiar el aviso del agente."
  case (.listsInfo, _): return "No se pudieron leer las listas. \(reinstall)"
  case (.listsSearch, _): return "No se pudo buscar en las listas. Vuelve a intentarlo."
  case (.allowScriptsAdd, _), (.allowScriptsRemove, _):
    // npm-guard.py dice en una línea por qué no se pudo, y es para la persona.
    let reason = said.replacingOccurrences(of: #"^npm-guard: "#, with: "", options: .regularExpression)
    return reason.isEmpty ? "No se cambió la lista de scripts permitidos." : oneLine(reason, 600)
  case (.listsPrepare, _): return nil  // el programa ya dijo si se pudo y por qué
  case (.listsApply, _): return said.isEmpty ? "No se aplicaron las listas." : oneLine(said, 600)
  default: return said.isEmpty ? reinstall : said
  }
}

// --- Como administrador ---

/// Lo que la app corre con la contraseña de la persona. Los dos salen con 1 o 3 si no cambiaron nada, y dicen por qué.
enum AdminProgram {
  case ownList, waitDays, authorize
  case update(stage: String)
  case lists(stage: String)

  /// Siempre el de verdad, también en la app de prueba, que no lo corre.
  fileprivate var command: String {
    switch self {
    case .ownList: return "/bin/zsh -f '/Library/Application Support/MacCodeGuard/own-list.zsh'"
    case .waitDays: return "/bin/zsh -f '/Library/Application Support/MacCodeGuard/wait-days.zsh'"
    // Solo pide la contraseña a macOS: mientras la Mac la recuerda unos minutos, el paso que aplica no la vuelve a pedir.
    case .authorize: return "/usr/bin/true"
    case .update(let stage):
      return "/bin/zsh -f \(shellWord(stage + "/install/install-root.zsh")) \(shellWord(stage))"
    case .lists(let stage):
      return "/bin/zsh -f '/Library/Application Support/MacCodeGuard/apply-lists.zsh' \(shellWord(stage))"
    }
  }

  /// Si no dijo por qué.
  fileprivate var failure: String {
    switch self {
    case .ownList: return "No se pudo cambiar la lista. Vuelve a instalar mac-code-guard."
    case .waitDays: return "No se pudo cambiar la espera. Vuelve a instalar mac-code-guard."
    case .authorize: return "No se pidió el permiso de administrador. Vuelve a intentarlo."
    case .update: return "No se pudo instalar la versión nueva. Vuelve a intentarlo."
    case .lists: return "No se aplicaron las listas. Vuelve a intentarlo."
    }
  }

  /// Si la carpeta que lleva escrito el programa tiene un byte 0: el shell cortaría ahí lo que sigue.
  fileprivate var hasNul: Bool {
    switch self {
    case .ownList, .waitDays, .authorize: return false
    case .update(let stage), .lists(let stage): return stage.utf8.contains(0)
    }
  }
}

/// El argumento como lo escribe el shell, dentro de $'…': lo que no es una letra sin tilde, un número o un signo de una
/// ruta va por su número. Se hace byte por byte, como lee el shell: para Swift, una comilla con una tilde encima es
/// otra letra, y no se encontraría al buscar comillas.
private func shellWord(_ argument: String) -> String {
  let plain = Set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._/~-".utf8)
  let bytes = argument.utf8.map { plain.contains($0) ? String(UnicodeScalar($0)) : String(format: "\\%03o", Int32($0)) }
  return "$'\(bytes.joined())'"
}

/// El AppleScript que corre ese programa con el cuadro de contraseña de macOS. Después de lo que diga el programa va su
/// código, en otra línea: así no importa qué hace AppleScript con un error.
///
/// nil si no se puede escribir solo con ASCII, o si un argumento lleva un byte 0, donde el shell lo cortaría.
func adminScript(_ program: AdminProgram, _ arguments: [String]) -> String? {
  let words = arguments.map(shellWord).joined(separator: " ")
  let command = (words.isEmpty ? program.command : "\(program.command) \(words)") + " 2>&1; printf '\\n%s' $?"
  let text = command.replacingOccurrences(of: "\\", with: "\\\\", options: .literal)
  let script = "do shell script \"\(text)\" with administrator privileges without altering line endings"
  // Un byte 0 lo cortaría: ni en un argumento ni en la carpeta que ya viene escrita en la orden.
  guard script.utf8.allSatisfy({ $0 < 128 }), !program.hasNul,
    !arguments.contains(where: { $0.utf8.contains(0) }) else { return nil }
  return script
}

struct ScriptAnswer {
  var text: String?
  var errorNumber: Int?
}

struct UpdateStep: Equatable {
  var ok: Bool
  var message: String
  var stage: String
}

/// Lo que contesta update_install.py: un JSON con ok, message y, al preparar, el stage.
func parseUpdateStep(_ outcome: Outcome) -> UpdateStep? {
  guard let object = try? JSONSerialization.jsonObject(with: Data(outcome.output.utf8)) as? [String: Any],
    let ok = object["ok"] as? Bool
  else { return nil }
  let message = String(visible((object["message"] as? String) ?? "").unicodeScalars.prefix(1200))
  let stage = (object["stage"] as? String) ?? ""
  if !stage.isEmpty && (!stage.hasPrefix("/") || stage.contains("\0")) { return nil }
  return UpdateStep(ok: ok, message: message, stage: stage)
}

/// Espera a que termine. Con el cuadro de contraseña abierto puede tardar lo que quiera la persona, y mientras tanto
/// la app tiene que seguir avisando: por eso no va en el hilo principal. AppleScript lo permite
/// (OSALanguage.isThreadSafe).
///
/// La app de prueba no corre ninguno: cambiaría lo que está instalado de verdad.
func runScript(_ source: String) -> ScriptAnswer {
  guard testRoot.isEmpty else { return ScriptAnswer(text: inTestApp + "\n1") }
  var error: NSDictionary?
  let answer = NSAppleScript(source: source)?.executeAndReturnError(&error)
  if let error { return ScriptAnswer(errorNumber: error[NSAppleScript.errorNumber] as? Int ?? 0) }
  return ScriptAnswer(text: answer?.stringValue)
}

enum ChangeResult: Equatable {
  case done, cancelled, failed(String)
  case partly(String)  // el número de la espera cambió, y falta algo que le toca a la persona
}

/// `run` es runScript, menos en las pruebas.
func runAsAdministrator(
  _ program: AdminProgram, _ arguments: [String], run: (String) -> ScriptAnswer
) -> ChangeResult {
  guard let script = adminScript(program, arguments) else {
    return .failed("Tiene caracteres que no se pueden usar. Cámbialos y vuelve a intentarlo.")
  }
  return changeResult(run(script), program)
}

func changeResult(_ answer: ScriptAnswer, _ program: AdminProgram) -> ChangeResult {
  if answer.errorNumber == -128 { return .cancelled }
  let lines = (answer.text ?? "").components(separatedBy: "\n"), code = lines.last ?? ""
  if code == "0" { return .done }
  let reason = visible(lines.dropLast().joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines))
  return .failed(["1", "3"].contains(code) && !reason.isEmpty ? reason : program.failure)
}
