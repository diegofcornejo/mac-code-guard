// Lee la carpeta de datos cada pocos segundos y les pide los cambios a los programas instalados. No usa la pantalla.

import Combine
import Foundation

/// Lo que otro programa de mac-code-guard le pide a la app, con un archivo vacío en la carpeta de datos. Cualquier programa de la
/// persona puede dejarlo: por eso solo sirve para mostrar algo.
struct Requests: Equatable {
  var icon = false    // mostrar el ícono: `mac-code-guard --show-icon`
  var window = false  // abrir la ventana: install.zsh, al terminar
}

/// Un pedido que no se puede borrar se atiende una sola vez.
struct Asked {
  private var seen = false

  mutating func isNew(_ asks: Bool) -> Bool {
    defer { seen = asks }
    return asks && !seen
  }
}

/// Lo que se leyó de una vez.
private struct Reading {
  var status: GuardStatus?
  var open = OpenList()
  var update = Update()
  var build = Build(version: .missing, commit: .missing)
  var wait = Wait()
  var hidden: HiddenAlert?
  var browsers: [BrowserState] = []
  var browsersNote: String?
  var repos: [RepoReport] = []
  var unreadable: [String] = []
  var log: (events: [GuardEvent], rows: [LogRow], damaged: Bool)?  // solo si la ventana está abierta
  var requests = Requests()
  var listsCheck = ListsCheck()
}

/// Los archivos. Se usa siempre desde la misma cola, que no es la principal.
private final class Reader {
  private let status, open, update, browsers, log: String
  private let showIcon, showWindow: String  // los pedidos
  private let place: Place
  private let statusFile: WatchedFile<GuardStatus?>
  private let openFile: WatchedFile<OpenList>
  private let updateFile: WatchedFile<Update>
  private let browsersFile: WatchedFile<Browsers?>
  private let logFile: WatchedFile<(events: [GuardEvent], damaged: Bool)>
  private let repoFile: WatchedFile<[RepoReport]>
  private let listsCheckFile: WatchedFile<ListsCheck>
  private var wasHidden = false  // si la última vez faltaba en open.json una alerta que dice status.json
  private var wait = SeenWait()

  init(_ place: Place) {
    self.place = place
    (status, open, update) = (place.data + "/status.json", place.data + "/open.json", place.data + "/update.json")
    (browsers, log) = (place.data + "/browsers.json", place.data + "/events.jsonl")
    (showIcon, showWindow) = (place.data + "/request-show-icon", place.data + "/request-show-window")
    statusFile = WatchedFile(status, parse: parseStatus) { readContents($0, limit: maxSmall) }
    openFile = WatchedFile(open, parse: parseOpen) { readContents($0, limit: maxOpen) }
    updateFile = WatchedFile(update, parse: parseUpdate) { readContents($0, limit: maxSmall) }
    browsersFile = WatchedFile(browsers, parse: parseBrowsers) { readContents($0, limit: maxBrowsers) }
    logFile = WatchedFile(log) {
      ($0.data.map(parseEvents) ?? [], $0 == .unreadable)
    } read: { readTail($0, limit: maxLog) }
    repoFile = WatchedFile(place.data + "/repositories.json") {
      $0.data.map(parseRepos) ?? []
    } read: { readContents($0, limit: maxRepos) }
    listsCheckFile = WatchedFile(place.data + "/lists-check.json", parse: parseListsCheck) {
      readContents($0, limit: maxSmall)
    }
  }

  func read(withLog: Bool, clock: () -> Date) -> Reading {
    let before = stamp(status)
    var reading = Reading(
      status: statusFile.value(), open: openFile.value(), update: updateFile.value(), build: place.build,
      wait: wait.update(place.wait, now: clock()),
      requests: Requests(icon: !stamp(showIcon).isEmpty, window: !stamp(showWindow).isEmpty))
    func findHidden() -> HiddenAlert? { findHiddenAlert(reading.status, reading.open, log: logFile.value().events) }
    reading.hidden = findHidden()
    if reading.hidden != nil && !wasHidden {
      // events.py guarda primero open.json y después status.json. Quien lee entre los dos ve escondida una alerta que
      // se acaba de cerrar: espera a que escriba el segundo.
      let limit = ProcessInfo.processInfo.systemUptime + 3
      while stamp(status) == before && ProcessInfo.processInfo.systemUptime < limit { usleep(50_000) }
      (reading.status, reading.open) = (statusFile.value(), openFile.value())
      reading.hidden = findHidden()
    }
    wasHidden = reading.hidden != nil
    let saved = browsersFile.value(), state = reading.status, list = reading.open
    let now = clock()  // después de leer: antes pudo esperar, y ese archivo parecería del futuro
    reading.browsers = browserStates(saved, list, now: now, canRead: state != nil && state?.fda != false)
    reading.repos = repoFile.value()
    reading.listsCheck = listsCheckFile.value()
    // Sin el estado, una lista abierta también dice que ya hubo una revisión.
    let hasReview = state.map { $0.fullTs != nil } ?? !list.isMissing
    reading.browsersNote = browsersNote(saved, reading.browsers, list, now: now, hasReview: hasReview)
    let files = [status, open, place.data + "/reviewed.json", browsers, log]
    reading.unreadable = files.filter { !canRead($0) || $0 == open && reading.open.damaged }
      .map { String($0.dropFirst(place.data.count + 1)) }
    if withLog {
      let (events, damaged) = logFile.value(), times = stamp(update)
      let found = times.count > 3 ? Date(timeIntervalSince1970: Double(times[3])) : Date()  // cuándo se escribió
      let merged = mergeEvents(events, reading.open)
      let all = addUpdate(merged, reading.update, installed: reading.build.version, now: found)
      reading.log = (all, groupEvents(all), damaged)
    }
    return reading
  }
}

final class Monitor: ObservableObject {
  @Published private(set) var summary = Summary()
  @Published private(set) var open = OpenList()
  @Published private(set) var update = Update()
  @Published private(set) var build = Build(version: .missing, commit: .missing)
  @Published private(set) var wait: Wait
  @Published private(set) var events: [GuardEvent] = []
  @Published private(set) var rows: [LogRow] = []
  @Published private(set) var logIsDamaged = false
  @Published private(set) var check = CheckState.idle
  @Published private(set) var advice: Advice?
  /// Lo que dice «Estado».
  @Published private(set) var report: Overview
  /// Lo que se bloquea y se vigila. nil: no se ha pedido, o no se pudo leer.
  @Published private(set) var list: WatchList?
  @Published private(set) var listProblem: String?
  /// Los proyectos en que la persona confía. nil: no se han pedido, o no se pudieron leer.
  @Published private(set) var projects: [TrustedProject]?
  @Published private(set) var projectsProblem: String?
  @Published private(set) var firewall = Firewall.unknown
  /// El estado del sandbox, como lo dice `sandbox_info.py`. Sin motor, `.none`.
  @Published private(set) var sandbox = SandboxState.none
  /// Los últimos informes de «Repositorios», de `repositories.json`.
  @Published private(set) var repos: [RepoReport] = []
  /// Mientras se termina la instalación, y hasta que el estado lo diga: si no, el botón ofrecería lo que ya se hizo.
  @Published private(set) var isFinishing = false
  private var hasFinished = false
  /// Mientras se arma la imagen del sandbox, y si no se pudo.
  @Published private(set) var sandboxPreparing = false
  @Published private(set) var sandboxProblem: String?
  @Published private(set) var sandboxInstalling = false
  @Published private(set) var sandboxInstallProblem: String?
  @Published private(set) var sandboxEngineProblem: String?
  @Published private(set) var sandboxOffersClonePrompt = false
  @Published private(set) var agentProblem: String?
  /// Lo que dice «Recomendaciones» de cada navegador, y lo que va en lugar de las filas. Vacío hasta la primera lectura.
  @Published private(set) var browsers: [BrowserState] = []
  @Published private(set) var browsersNote: String?
  /// Si se vigila tu navegador, como lo dice `browser_watch.py state`. Apagada no se lee ningún navegador.
  @Published private(set) var browserWatch = false
  @Published private(set) var browserWatchProblem: String?
  @Published private(set) var npmGuard: Bool?
  @Published private(set) var npmGuardProblem: String?
  @Published private(set) var savingNpmGuard = false
  private var readingNpmGuard = false
  var showsNpmGuard = false { didSet { if showsNpmGuard { loadNpmGuard() } } }
  /// El permiso de Acceso total al disco de la vigilancia, tal como lo dice `status.json`. nil: no se sabe.
  @Published private(set) var fda: Bool?
  /// lists-check.json: cuándo se buscaron listas nuevas y cuáles hay.
  @Published private(set) var listsCheck = ListsCheck()
  /// Las cinco listas, lo que se sabe de las nuevas y los scripts permitidos, como lo dice `lists_info.py info`.
  @Published private(set) var lists: ListsInfo?
  @Published private(set) var listsProblem: String?
  /// Mientras se preparan las listas nuevas, y mientras se aplican con la contraseña de macOS.
  @Published private(set) var listsPreparing = false
  @Published private(set) var listsApplying = false
  /// Una alerta que dice el estado y que no está en `open`.
  private(set) var hiddenAlert: HiddenAlert?

  let place: Place
  var showsLog = false { didSet { if showsLog { refresh() } } }
  /// En cada vuelta desde la primera lectura, aunque no haya cambiado nada: la hora también cambia el ícono.
  var onTick: () -> Void = {}
  /// Después de leer. Dice si alguien pidió que vuelva el ícono.
  var onRead: (Requests) -> Void = { _ in }

  private let clock: () -> Date
  private let search: (Place) -> Firewall
  private let script: (String) -> ScriptAnswer
  private let reader: Reader
  private let reading = DispatchQueue(label: "leer", qos: .utility)
  private let orders = DispatchQueue(label: "pedidos", qos: .userInitiated)  // uno detrás del otro
  private let searching = DispatchQueue(label: "buscar", qos: .utility)
  private let administrator = DispatchQueue(label: "administrador")  // un cuadro de contraseña a la vez
  private let repository = DispatchQueue(label: "repositorio", qos: .userInitiated)  // análisis y preparar imagen
  private let finishing = DispatchQueue(label: "terminar", qos: .userInitiated)  // tarda: no detiene los demás pedidos
  private var last = Reading()
  private var isReading = false
  private var readAgain = false
  private var isSearching = false
  private var lastSearch = Date.distantPast
  private var timer: Timer?

  /// `search` es findFirewall y `script`, runScript, menos en las pruebas. `clock` también se llama desde la cola que lee.
  init(
    place: Place, clock: @escaping () -> Date = { Date() }, search: @escaping (Place) -> Firewall = findFirewall,
    script: @escaping (String) -> ScriptAnswer = runScript
  ) {
    (self.place, self.clock, self.search, self.script) = (place, clock, search, script)
    reader = Reader(place)
    // Antes de la primera lectura, la ventana ya dice el número que eligió la persona.
    let wait = place.wait
    (self.wait, last.wait) = (wait, wait)
    report = overview(
      Summary(), status: nil, open: OpenList(), advice: nil, check: .idle, list: nil, wait: wait, now: .distantPast)
  }

  func start() {
    let timer = Timer(timeInterval: 3, repeats: true) { [weak self] _ in self?.refresh() }
    timer.tolerance = 0.5
    RunLoop.main.add(timer, forMode: .common)  // también con el menú abierto
    self.timer = timer
    read()
    loadBrowserWatch()  // la opción se ve desde el arranque, sin abrir «Recomendaciones»
    loadNpmGuard()
  }

  func refresh() {
    if showsNpmGuard { loadNpmGuard() }
    show()
    read()
    if !(0..<60).contains(clock().timeIntervalSince(lastSearch)) { lookForFirewall() }
  }

  /// En su propia cola: una carpeta en un disco de red puede no contestar nunca, y una recomendación no puede atrasar una
  /// alerta. Mientras no contesta, no se pide otra.
  func lookForFirewall() {
    guard !isSearching else { return }
    (isSearching, lastSearch) = (true, clock())
    searching.async { [self] in
      let found = search(place)
      DispatchQueue.main.async { [self] in
        isSearching = false
        if firewall != found { firewall = found }
      }
    }
  }

  private func read() {
    guard !isReading else {
      readAgain = true
      return
    }
    isReading = true
    let withLog = showsLog
    reading.async { [self] in
      let found = reader.read(withLog: withLog, clock: clock)
      DispatchQueue.main.async { [self] in
        (isReading, last) = (false, found)
        show()
        onRead(found.requests)
        if readAgain {
          readAgain = false
          refresh()
        }
      }
    }
  }

  /// Publica solo lo que cambió, para no dibujar de más.
  private func show() {
    func set<Value: Equatable>(_ path: ReferenceWritableKeyPath<Monitor, Value>, _ value: Value) {
      if self[keyPath: path] != value { self[keyPath: path] = value }
    }
    let now = clock()
    set(\.open, last.open)
    set(\.update, last.update)
    set(\.build, last.build)
    set(\.wait, last.wait)
    set(\.summary, summarize(
      last.status, open: last.open, version: last.build.version, wait: last.wait, now: now, browserWatch: browserWatch))
    if hasFinished && summary.state != .setup { (isFinishing, hasFinished) = (false, false) }
    set(\.check, check.next(lastCheck: last.status?.fullTs, now: now))
    set(\.advice, findAdvice(last.status, check: check, unreadable: last.unreadable, now: now))
    set(\.fda, last.status?.fda)
    let listsNow = reconcileLists(last.listsCheck, lists)
    set(\.listsCheck, listsNow)
    set(\.report, overview(
      summary, status: last.status, open: last.open, advice: advice, check: check, list: list, wait: last.wait,
      now: now, sandbox: sandbox, lists: listsNow, browserWatch: browserWatch, npmGuard: npmGuard))
    set(\.browsers, last.browsers)
    set(\.browsersNote, last.browsersNote)
    set(\.repos, last.repos)
    hiddenAlert = last.hidden
    if let log = last.log {
      set(\.events, log.events)
      set(\.rows, log.rows)
      set(\.logIsDamaged, log.damaged)
    }
    onTick()
  }

  var newVersion: String? { update.newer(than: summary.version) }

  /// Hay una alerta que atender antes de actualizar o de desinstalar.
  var hasUnresolvedAlert: Bool {
    summary.state == .alert || hiddenAlert != nil || open.waiting.contains { $0.event.level == .alerta }
  }

  // --- Pedidos ---

  /// Corre un programa y después dice por qué no se pudo, o nil.
  func perform(_ order: Order, then: @escaping (String?) -> Void = { _ in }) {
    ask(order) { then(problem(order, $0)) }
  }

  func ask(_ order: Order, limit: Double = 30, then: @escaping (Outcome) -> Void) {
    orders.async { [self] in
      let outcome = run(place.words(for: order), environment: place.environment, limit: limit)
      finish { then(outcome) }
    }
  }

  /// Revisa qué motores hay y si la imagen está lista. No cambia el estado si no se pudo.
  func loadSandbox(then: @escaping () -> Void = {}) {
    ask(.sandbox) { [self] outcome in
      if outcome.code == 0, let state = parseSandboxState(Data(outcome.output.utf8)) {
        sandbox = state
        show()
      }
      then()
    }
  }

  /// Corre el análisis en su propia cola: no deja esperando al resto de la ventana. El informe queda en el archivo.
  func analyzeRepo(_ address: String, install: Bool, packageCode: Bool,
                   then: @escaping (Outcome) -> Void) {
    repository.async { [self] in
      let outcome = run(place.words(for: .analyzeRepo(address, install, packageCode)),
                        environment: place.environment, limit: sandboxLimit)
      DispatchQueue.main.async { then(outcome) }
    }
  }

  /// Clona la versión analizada en una carpeta nueva de la Mac. El programa no ejecuta nada del repositorio.
  func cloneRepo(_ address: String, branch: String, commit: String, parent: String,
                 then: @escaping (Outcome) -> Void) {
    repository.async { [self] in
      let outcome = run(place.words(for: .cloneRepo(address: address, branch: branch, commit: commit, parent: parent)),
                        environment: place.environment, limit: 900)
      DispatchQueue.main.async { then(outcome) }
    }
  }

  /// El motor del sandbox para los próximos análisis y preparaciones.
  func setSandboxEngine(_ engine: SandboxEngine) {
    sandboxEngineProblem = nil
    ask(.setSandboxEngine(engine.rawValue)) { [self] outcome in
      if outcome.code != 0 { sandboxEngineProblem = problem(.setSandboxEngine(engine.rawValue), outcome) }
      loadSandbox()
    }
  }

  /// Enciende o apaga la pregunta antes de cada «git clone» en la Terminal.
  func setClonePrompt(_ on: Bool) {
    ask(.setClonePrompt(on)) { [self] _ in loadSandbox() }
  }

  /// Descarga, verifica y abre el instalador oficial de Apple container; después prepara la imagen.
  func installSandbox() {
    guard !sandboxInstalling else { return }
    sandboxInstalling = true
    sandboxInstallProblem = nil
    repository.async { [self] in
      let outcome = run(place.words(for: .installSandbox), environment: place.environment, limit: sandboxLimit)
      DispatchQueue.main.async { [self] in
        sandboxInstalling = false
        if outcome.code == 0, let state = parseSandboxState(Data(outcome.output.utf8)) {
          sandbox = state
          sandboxInstallProblem = nil
          show()
          if !state.clonePrompt { sandboxOffersClonePrompt = true }
        } else {
          let object = try? JSONSerialization.jsonObject(with: Data(outcome.output.utf8)) as? [String: Any]
          let message = oneLine(visible((object?["message"] as? String) ?? ""), 500)
          sandboxInstallProblem = message.isEmpty ? problem(.installSandbox, outcome) : message
        }
      }
    }
  }

  /// Lo que contestó la persona cuando el instalador ofreció activar la pregunta al clonar.
  func answerClonePrompt(_ yes: Bool) {
    sandboxOffersClonePrompt = false
    if yes { setClonePrompt(true) }
  }

  /// Enciende o apaga el aviso previo de un agente, cambiando su configuración.
  func setAgent(_ id: String, on: Bool) {
    agentProblem = nil
    ask(.setAgent(id, on)) { [self] outcome in
      if outcome.code != 0 {
        let object = try? JSONSerialization.jsonObject(with: Data(outcome.output.utf8)) as? [String: Any]
        let message = oneLine(visible((object?["message"] as? String) ?? ""), 500)
        agentProblem = message.isEmpty ? problem(.setAgent(id, on), outcome) : message
      }
      loadSandbox()
    }
  }

  /// Agrega o quita un dueño en los que se confía, con la forma «servidor/dueño».
  func setOwner(_ value: String, on: Bool) {
    let parts = value.split(separator: "/", maxSplits: 1, omittingEmptySubsequences: false).map(String.init)
    guard parts.count == 2, !parts[0].isEmpty, !parts[1].isEmpty else { return }
    ask(on ? .addOwner(parts[0], parts[1]) : .removeOwner(parts[0], parts[1])) { [self] _ in loadSandbox() }
  }

  /// Quita un informe del historial de «Repositorios».
  func removeReport(_ id: String, then: @escaping (Outcome) -> Void) {
    ask(.removeReport(id)) { outcome in then(outcome) }
  }

  /// Prepara la imagen del sandbox; la primera vez tarda varios minutos. No se pide dos veces a la vez.
  func prepareSandbox() {
    guard !sandboxPreparing else { return }
    sandboxPreparing = true
    sandboxProblem = nil
    repository.async { [self] in
      let outcome = run(place.words(for: .prepareSandbox), environment: place.environment, limit: sandboxLimit)
      DispatchQueue.main.async { [self] in
        sandboxPreparing = false
        if outcome.code == 0, let state = parseSandboxState(Data(outcome.output.utf8)) {
          sandbox = state
          sandboxProblem = nil
          show()
        } else {
          sandboxProblem = problem(.prepareSandbox, outcome)
        }
      }
    }
  }

  /// Lee otra vez y contesta. `then` no corre dentro de un bloque de la cola principal: si se quedara esperando a la
  /// persona, no correría ningún otro bloque, y una alerta que llegara mientras tanto no se avisaría.
  private func finish(_ then: @escaping () -> Void) {
    RunLoop.main.perform(inModes: [.common]) { [self] in
      refresh()
      then()
    }
    CFRunLoopWakeUp(CFRunLoopGetMain())
  }

  /// Aquí sale el cuadro de contraseña de macOS. La app no la ve.
  func change(_ program: AdminProgram, _ arguments: [String], then: @escaping (ChangeResult) -> Void) {
    administrator.async { [self] in
      let result = runAsAdministrator(program, arguments, run: script)
      finish { then(result) }
    }
  }

  /// Primero el número, como administrador. Solo si se guardó, los archivos de npm, pnpm, bun y yarn, como la persona.
  func changeWait(_ change: WaitChange, then: @escaping (ChangeResult) -> Void) {
    self.change(.waitDays, ["\(change.days)"]) { [self] result in
      guard result == .done else { return then(result) }
      perform(.updateWait(was: change.old)) { then($0.map { .partly($0) } ?? .done) }
    }
  }

  func loadList() {
    ask(.list) { [self] outcome in
      list = parseWatchList(outcome)
      listProblem = list == nil ? problem(.list, outcome) ?? "Vuelve a instalar mac-code-guard." : nil
      show()
    }
  }

  // --- npm-guard ---

  /// Los pedidos se ejecutan en serie. Si se pidió guardar durante la lectura,
  /// descarta ese resultado: después de guardar se lee otra vez.
  private func loadNpmGuard(afterSave: Bool = false) {
    guard !readingNpmGuard, !savingNpmGuard || afterSave else { return }
    readingNpmGuard = true
    ask(.npmGuardState) { [self] outcome in
      readingNpmGuard = false
      if savingNpmGuard && !afterSave { return }
      let value = parseNpmGuardState(outcome)
      if npmGuard != value {
        npmGuard = value
        show()
      }
      if afterSave { savingNpmGuard = false }
    }
  }

  func setNpmGuard(_ on: Bool) {
    guard !savingNpmGuard else { return }
    savingNpmGuard = true
    npmGuardProblem = nil
    perform(.setNpmGuard(on)) { [self] reason in
      npmGuardProblem = reason
      loadNpmGuard(afterSave: true)
    }
  }

  // --- Vigilar tu navegador ---

  /// Lee si se vigila tu navegador, como lo dice `browser_watch.py state`. Después dice por qué no se pudo, o nil.
  func loadBrowserWatch(then: @escaping (String?) -> Void = { _ in }) {
    ask(.browserWatch) { [self] outcome in
      let reason: String?
      if let state = parseBrowserWatch(outcome) {
        browserWatch = state
        reason = nil
        show()  // la fila de «Estado» y su aviso dependen de la opción
      } else {
        reason = problem(.browserWatch, outcome) ?? "No se pudo leer si se vigilan tus navegadores."
      }
      browserWatchProblem = reason
      then(reason)
    }
  }

  /// Enciende o apaga «Vigilar tu navegador». No pide la contraseña de administrador: es un archivo de tu carpeta de
  /// datos. Después lee lo que quedó guardado y dice por qué no se pudo, o nil.
  func setBrowserWatch(_ on: Bool, then: @escaping (String?) -> Void = { _ in }) {
    browserWatchProblem = nil
    ask(.setBrowserWatch(on)) { [self] outcome in
      let reason = problem(.setBrowserWatch(on), outcome)
      loadBrowserWatch { [self] readProblem in
        if let reason {
          // Lo que no se pudo al cambiar es lo que hay que decir: si es un error, el archivo quedó como estaba.
          browserWatchProblem = reason
          return then(reason)
        }
        then(readProblem)
      }
    }
  }

  // --- Las listas de dominios ---

  /// Lee lo que dice `lists_info.py info`: las cinco listas, lo que se sabe de las nuevas y los scripts permitidos.
  func loadLists(then: @escaping () -> Void = {}) {
    ask(.listsInfo) { [self] outcome in
      listsProblem = nil
      if outcome.code == 0, let found = parseListsInfo(Data(outcome.output.utf8)) {
        lists = found
      } else {
        listsProblem = problem(.listsInfo, outcome) ?? "No se pudieron leer las listas."
      }
      show()
      then()
    }
  }

  /// Busca un dominio en las listas que valen en esta Mac. Sin red: lo hace lists_info.py.
  func searchLists(_ query: String, then: @escaping (ListsSearch?) -> Void) {
    ask(.listsSearch(query)) { outcome in
      then(outcome.code == 0 ? parseListsSearch(Data(outcome.output.utf8)) : nil)
    }
  }

  /// Agrega o quita un paquete de los scripts de instalación permitidos, con la misma implementación que
  /// `mcg npm-guard permitir`. No pide contraseña. Después dice por qué no se pudo, o nil.
  func changeAllowed(_ name: String, add: Bool, then: @escaping (String?) -> Void = { _ in }) {
    let order: Order = add ? .allowScriptsAdd(name) : .allowScriptsRemove(name)
    perform(order) { [self] reason in
      loadLists { then(reason) }
    }
  }

  /// Baja y valida las listas nuevas sin pedir permisos, y devuelve lo que dijo list_update.py: la carpeta preparada,
  /// que es vacía si no hay nada nuevo. `name` es la lista que se quiere actualizar, o «» para las cinco.
  func prepareLists(_ name: String = "", then: @escaping (UpdateStep) -> Void) {
    listsPreparing = true
    ask(.listsPrepare(name), limit: 180) { [self] outcome in
      listsPreparing = false
      let step = parseUpdateStep(outcome) ?? UpdateStep(
        ok: false, message: problem(.listsPrepare(name), outcome) ?? "No se pudo preparar la actualización de las listas.",
        stage: "")
      then(step)
    }
  }

  /// Aplica, con la contraseña de macOS, la carpeta que preparó `prepareLists`. Primero pide el permiso a macOS (`asking`)
  /// y después aplica de verdad (`applying`), mientras la Mac recuerda el permiso unos minutos. Si la persona cancela, no
  /// cambia nada. Al terminar lee las listas otra vez.
  func applyLists(
    _ stage: String, phase: @escaping (ListsApplyPhase) -> Void = { _ in },
    then: @escaping (ChangeResult) -> Void = { _ in }
  ) {
    listsApplying = true
    phase(.asking)
    change(.authorize, []) { [self] answer in
      guard answer == .done else {
        listsApplying = false
        return then(answer)
      }
      phase(.applying)
      change(.lists(stage: stage), []) { [self] result in
        listsApplying = false
        loadLists { then(result) }
      }
    }
  }

  func loadProjects(then: @escaping () -> Void = {}) {
    ask(.projects) { [self] outcome in
      projects = parseProjects(outcome)
      projectsProblem = projects == nil ? problem(.projects, outcome) ?? "Vuelve a instalar mac-code-guard." : nil
      then()
    }
  }

  /// Quita ese proyecto y lee la lista otra vez. Después dice por qué no se pudo, o nil.
  func forget(_ project: TrustedProject, then: @escaping (String?) -> Void) {
    guard testRoot.isEmpty else { return then(inTestApp) }
    perform(.forget(project.path)) { [self] reason in loadProjects { then(reason) } }
  }

  func checkNow(then: @escaping (String?) -> Void) {
    let before = check
    check = check.askAgain(last.status, now: clock())
    perform(.check) { [self] reason in
      if reason != nil { check = before }  // no se pidió nada: vale lo que se sabía
      then(reason)
    }
  }

  /// Termina la instalación. Lo decide el programa, que revisa todo otra vez: aquí no se da nada por confirmado. Espera a la
  /// vigilancia hasta dos minutos.
  func finishInstall(then: @escaping (String?) -> Void) {
    guard !isFinishing else { return }
    isFinishing = true
    finishing.async { [self] in
      let outcome = run(place.words(for: .finishInstall), environment: place.environment, limit: 180)
      finish { [self] in
        if outcome.code == 0 { hasFinished = true } else { isFinishing = false }
        then(problem(.finishInstall, outcome))
      }
    }
  }

  /// De uno en uno, con el contenido que vio la persona. Dice el primer problema.
  func review(_ items: [OpenEvent], then: @escaping (String?) -> Void) {
    guard let item = items.first else { return then(nil) }
    perform(.review(key: item.key, digest: item.digest, state: item.event.state)) { [self] reason in
      if let reason { return then(reason) }
      review(Array(items.dropFirst()), then: then)
    }
  }
}
