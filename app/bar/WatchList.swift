// «Protecciones»: lo que se bloquea y se vigila, lo que la persona agrega o quita, los proyectos en que confía y las
// listas de dominios. Las vistas están en WatchView.swift, ProjectsView.swift y ListsView.swift.

import Combine
import Foundation

struct WatchEntry: Codable, Equatable {
  let value: String
  let own: Bool  // la agregó la persona
}

/// Lo que imprime `mac-code-guard --list --json`.
struct WatchList: Codable, Equatable {
  var domains: [WatchEntry]
  var files: [WatchEntry]
  var traces: [String]
  var error: String?  // por qué no se puede leer lo de la persona. Lo del repositorio sí está

  /// Con la lista dañada, own-list.zsh no acepta cambios.
  var canChange: Bool { error == nil }
}

/// nil si el programa no la pudo mostrar.
func parseWatchList(_ outcome: Outcome) -> WatchList? {
  guard [0, 5].contains(outcome.code) else { return nil }
  return try? JSONDecoder().decode(WatchList.self, from: Data(outcome.output.utf8))
}

/// La ruta que dio el cuadro de elegir un archivo, con ~/ si está en la carpeta personal. macOS puede escribir las
/// tildes de otra forma que en `home`, y own_list.py compara bytes.
func fromHome(_ path: String, home: String) -> String {
  let start = URL(fileURLWithPath: home).path + "/", whole = URL(fileURLWithPath: path).path
  guard whole.utf8.starts(with: start.utf8) else { return path }
  return "~/" + String(decoding: whole.utf8.dropFirst(start.utf8.count), as: UTF8.self)
}

// --- «Proyectos» ---

/// Un proyecto en el que la persona confió al instalar.
struct TrustedProject: Codable, Equatable {
  let path: String
  let at: Date
  let gone: Bool?  // la carpeta ya no está. nil: no se sabe, porque lo que macOS protege no se mira
}

/// nil si la lista no se pudo leer. Es lo que imprime `npm-guard.py npm --projects --json`.
func parseProjects(_ outcome: Outcome) -> [TrustedProject]? {
  struct Answer: Decodable {
    let projects: [TrustedProject]
    let error: String?
  }
  let decoder = JSONDecoder()
  decoder.dateDecodingStrategy = .secondsSince1970
  guard outcome.code == 0, let answer = try? decoder.decode(Answer.self, from: Data(outcome.output.utf8)) else { return nil }
  return answer.error == nil ? answer.projects : nil
}

extension TrustedProject {
  /// La última carpeta de la ruta. Se busca por bytes: para Swift, una barra con una tilde encima es otra letra.
  var name: String {
    pathLine(path.utf8.split(separator: UInt8(ascii: "/")).last.map { String(decoding: $0, as: UTF8.self) } ?? path)
  }

  /// Dónde está, con ~/ si es en la carpeta personal. No usa URL, como `fromHome`: miraría si la carpeta existe, y macOS
  /// podría pedir un permiso.
  func place(home: String) -> String {
    let start = home + "/"
    guard path.utf8.starts(with: start.utf8) else { return pathLine(path) }
    return "~/" + pathLine(String(decoding: path.utf8.dropFirst(start.utf8.count), as: UTF8.self))
  }

  func detail(now: Date) -> String { gone == true ? "Esa carpeta ya no existe" : "confiaste " + dayOrTime(at, now: now) }
}

/// Una ruta que escribió otro, en una sola línea: un salto de línea se ve como «?». Ninguna pasa de 1024 letras.
private func pathLine(_ path: String) -> String {
  let letters = path.unicodeScalars.map { $0 == "\n" || $0 == "\t" ? "?" : $0 }
  return oneLine(visible(String(String.UnicodeScalarView(letters))), 1024)
}

// --- «Listas» ---

/// Las cinco listas de dominios, como las nombra lists_store.py, en el orden en que se muestran.
let listNames = ["known.txt", "pass_through.txt", "suffixes.txt", "shared_hosting.txt", "rdap.txt"]

/// Una de las cinco listas, como la describe `lists_info.py info`. Sin `count`: no se pudo leer, y no es que no tenga
/// entradas.
struct ListInfo: Equatable {
  var name: String
  var label: String
  var detail: String  // qué tiene
  var count: Int?
  var date: Date?  // el día del contenido de la lista
  var version: String?  // la de su fuente, si sale de una pública
  var updated: Date?  // cuándo se aplicó en esta Mac
  var source: String  // de dónde sale
  var sha256: String? = nil  // la huella de lo que vale en esta Mac
  var appliedSha256: String? = nil  // la que dice etc/lists.json que se aplicó
}

/// Lo que dice `lists_info.py info`: las listas, lo que se sabe de las nuevas y los scripts de instalación permitidos.
struct ListsInfo: Equatable {
  var updated: Date?  // cuándo se aplicó una lista por última vez en esta Mac
  var checked: Date?  // cuándo se buscaron listas nuevas
  var available: [String]
  var lists: [ListInfo]
  var allowed: [String]  // los paquetes que pueden ejecutar scripts de instalación
  var allowedError: String?
}

/// nil si eso no es lo que imprime `lists_info.py info`.
func parseListsInfo(_ data: Data) -> ListsInfo? {
  guard let raw = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
    let entries = raw["lists"] as? [[String: Any]] else { return nil }
  func text(_ value: Any?) -> String? { (value as? String).map { visible(String($0.unicodeScalars.prefix(maxText))) } }
  func time(_ value: Any?) -> Date? { (value as? String).flatMap(parseTime) }
  func names(_ value: Any?) -> [String] {
    let given = ((value as? [Any]) ?? []).compactMap { $0 as? String }
    return listNames.filter(given.contains)
  }
  var lists: [ListInfo] = []
  for entry in entries {
    guard let name = text(entry["name"]), listNames.contains(name) else { continue }
    let count = entry["count"] as? Int
    lists.append(ListInfo(
      name: name, label: text(entry["label"]) ?? name, detail: text(entry["description"]) ?? "",
      count: count.flatMap { $0 >= 1 ? $0 : nil },
      date: (entry["date"] as? String).flatMap(parseDay), version: text(entry["version"]),
      updated: time(entry["updated"]), source: text(entry["source"]) ?? "", sha256: parseSha(entry["sha256"]),
      appliedSha256: parseSha(entry["appliedSha256"])))
  }
  return ListsInfo(
    updated: time(raw["updated"]), checked: time(raw["checked"]), available: names(raw["available"]), lists: lists,
    allowed: ((raw["allowed"] as? [Any]) ?? []).compactMap { ($0 as? String).map { oneLine(visible($0), 214) } },
    allowedError: text(raw["allowedError"]).map { oneLine($0, 300) }.flatMap { $0.isEmpty ? nil : $0 })
}

/// Las listas nuevas que siguen siéndolo en esta Mac: descarta las que ya tienen la misma huella que la lista que vale,
/// como hace lists_info.py con etc/lists.json. Sin las listas leídas, deja lo que dijo lists-check.json.
func reconcileLists(_ check: ListsCheck, _ info: ListsInfo?) -> ListsCheck {
  guard let info else { return check }
  var current: [String: String] = [:], applied: [String: String] = [:]
  for list in info.lists {
    if let sha = list.sha256 { current[list.name] = sha }
    if let sha = list.appliedSha256 { applied[list.name] = sha }
  }
  var found = check
  found.available = check.available.filter { name in
    guard let pending = check.shas[name] else { return true }
    return pending != current[name] && pending != applied[name]
  }
  return found
}

/// Lo que muestra la página «Listas»: mientras carga, lo que no se pudo leer, o las listas. Con listas ya leídas, un
/// problema nuevo no se come lo que se mostraba: va arriba como aviso.
enum ListsPage: Equatable {
  case loading
  case failed(String)
  case ready(ListsInfo, warning: String?)
}

func listsPage(info: ListsInfo?, problem: String?) -> ListsPage {
  guard let info else { return problem.map(ListsPage.failed) ?? .loading }
  return .ready(info, warning: problem)
}

/// Un resultado del buscador de dominios.
struct ListsMatch: Equatable {
  enum Kind: String { case exact, covered, server }

  var list: String  // en cuál de las cinco está
  var entry: String  // la entrada o la regla que lo nombra
  var kind: Kind  // la misma, la cubre, o es el servidor RDAP de su terminación
  var rdap: String?  // el servidor RDAP que le toca
}

/// Lo que dice `lists_info.py search`.
struct ListsSearch: Equatable {
  var query: String
  var matches: [ListsMatch]
}

/// nil si eso no es lo que imprime `lists_info.py search`.
func parseListsSearch(_ data: Data) -> ListsSearch? {
  guard let raw = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
    let rows = raw["matches"] as? [Any] else { return nil }
  func text(_ value: Any?) -> String? { (value as? String).map { oneLine(visible($0), 300) } }
  /// Solo se muestra un servidor como los de rdap.txt: una dirección https con su nombre.
  func server(_ value: Any?) -> String? {
    guard let found = text(value), found.utf8.allSatisfy({ $0 > 32 && $0 < 127 }),
      let link = URL(string: found), link.scheme == "https", let host = link.host, !host.isEmpty
    else { return nil }
    return found
  }
  let matches = rows.compactMap { row -> ListsMatch? in
    guard let row = row as? [String: Any], let name = text(row["list"]), listNames.contains(name),
      let entry = text(row["entry"]), let kind = (row["kind"] as? String).flatMap(ListsMatch.Kind.init(rawValue:))
    else { return nil }
    return ListsMatch(list: name, entry: entry, kind: kind, rdap: server(row["rdap"]))
  }
  return ListsSearch(query: text(raw["query"]) ?? "", matches: matches)
}

// --- «Protecciones › Listas»: lo que se ve ---

/// Una fila de la tabla de las cinco listas.
struct ListsRow: Equatable {
  var name: String
  var label: String
  var detail: String
  var count: String
  var date: String
  var source: String?  // de dónde sale la lista, si lo dice
  var isNew: Bool  // hay una versión nueva en el repositorio
  var isReadable: Bool  // false si no se pudo leer la lista: no es lo mismo que una lista vacía
  var canUpdate: Bool  // false mientras se actualiza
}

/// «162 entradas», «1 entrada» o «No se sabe». Sin cantidad no es una lista vacía.
func listCountText(_ count: Int?) -> String {
  guard let count else { return "No se sabe" }
  return count == 1 ? "1 entrada" : "\(count) entradas"
}

/// Un día sin hora, como «29 dic» o «29 dic 2025», con el mismo formato local del resto de la app.
func listDay(_ date: Date, now: Date, calendar: Calendar = .current) -> String {
  let formatter = DateFormatter()
  formatter.locale = Locale(identifier: "es")
  formatter.calendar = calendar
  formatter.timeZone = calendar.timeZone
  formatter.dateFormat = calendar.isDate(date, equalTo: now, toGranularity: .year) ? "d MMM" : "d MMM yyyy"
  return formatter.string(from: date)
}

/// «Contenido del 29 dic» o «No se sabe».
func listDateText(_ date: Date?, now: Date, calendar: Calendar = .current) -> String {
  date.map { "Contenido del \(listDay($0, now: now, calendar: calendar))" } ?? "No se sabe"
}

/// Las filas de la tabla, en el orden en que las leyó lists_info.py. Mientras se actualiza, ninguna se puede volver a
/// pedir.
func listsRows(_ info: ListsInfo?, isUpdating: Bool, now: Date, calendar: Calendar = .current) -> [ListsRow] {
  guard let info else { return [] }
  return info.lists.map { list in
    ListsRow(
      name: list.name, label: list.label, detail: list.detail, count: listCountText(list.count),
      date: listDateText(list.date, now: now, calendar: calendar),
      source: list.source.isEmpty ? nil : list.source, isNew: info.available.contains(list.name),
      isReadable: list.count != nil, canUpdate: !isUpdating)
  }
}

/// Lo que va debajo de la descripción de una fila: cantidad, contenido y de dónde sale. Una lista que no se pudo leer lo
/// dice, y no se ve como si no tuviera entradas.
func listRowDetail(_ row: ListsRow) -> String {
  guard row.isReadable else { return "No se pudo leer la lista" }
  var parts = [row.count, row.date]
  if let source = row.source, !source.isEmpty { parts.append("Sale de \(source)") }
  return parts.joined(separator: " · ")
}

/// Las listas que no se pudieron leer: las que no vinieron en lo que leyó lists_info.py o las que llegaron sin cantidad
/// de entradas. Sin `count` no es una lista vacía: es una lista ilegible.
func unreadableLists(_ info: ListsInfo) -> [String] {
  let readable = Set(info.lists.filter { $0.count != nil }.map(\.name))
  return listNames.filter { !readable.contains($0) }
}

/// «No se pudo leer: known.txt.» o «No se pudieron leer: known.txt y rdap.txt.»
func unreadableListsText(_ names: [String]) -> String {
  (names.count == 1 ? "No se pudo leer: " : "No se pudieron leer: ") + joined(names) + "."
}

/// «La última actualización fue hoy a las 10:15.» o «Todavía no se actualizó.»
func listsUpdatedText(_ date: Date?, now: Date, calendar: Calendar = .current) -> String {
  guard let date else { return "Todavía no se actualizó." }
  return "La última actualización fue \(dayAndTime(date, now: now, calendar: calendar))."
}

/// «La última búsqueda fue hoy a las 11:00.» o «No se sabe cuándo se buscaron listas nuevas.»
func listsCheckedText(_ date: Date?, now: Date, calendar: Calendar = .current) -> String {
  guard let date else { return "No se sabe cuándo se buscaron listas nuevas." }
  return "La última búsqueda fue \(dayAndTime(date, now: now, calendar: calendar))."
}

/// «Hay listas nuevas: known.txt.» nil si no hay.
func listsAvailableText(_ available: [String]) -> String? {
  available.isEmpty ? nil : "Hay listas nuevas: \(joined(available))."
}

/// Un resultado del buscador de dominios, como se ve.
struct ListsSearchRow: Equatable {
  var list: String
  var label: String
  var entry: String
  var kind: String
  var rdap: String?
}

/// Cómo se dice que ese dominio está en esa lista.
func searchKindText(_ kind: ListsMatch.Kind, list: String) -> String {
  switch kind {
  case .exact: return "Coincide con una entrada"
  case .covered:
    switch list {
    case "suffixes.txt": return "La cubre una terminación pública"
    case "shared_hosting.txt": return "La cubre un alojamiento compartido"
    default: return "La cubre una entrada de esta lista"
    }
  case .server: return "Es el servidor RDAP de su terminación"
  }
}

/// Los resultados del buscador con el nombre de su lista, como se muestra cada uno.
func searchMatches(_ result: ListsSearch, lists: [ListInfo]) -> [ListsSearchRow] {
  let labels = Dictionary(lists.map { ($0.name, $0.label) }, uniquingKeysWith: { first, _ in first })
  return result.matches.map { match in
    ListsSearchRow(
      list: match.list, label: labels[match.list] ?? match.list, entry: match.entry,
      kind: searchKindText(match.kind, list: match.list), rdap: match.rdap)
  }
}

/// Lo que dice el buscador cuando no hay resultados, o nil si hay.
func searchNote(_ result: ListsSearch, matches: [ListsSearchRow]) -> String? {
  guard matches.isEmpty else { return nil }
  return result.query.isEmpty
    ? "Escribe un dominio para buscar en las listas."
    : "«\(result.query)» no está en ninguna de las cinco listas."
}

/// Los scripts permitidos que coinciden con lo escrito, sin distinguir mayúsculas ni tildes.
func allowedMatches(_ allowed: [String], query: String) -> [String] {
  let words = query.trimmingCharacters(in: .whitespacesAndNewlines)
  guard !words.isEmpty else { return allowed }
  return allowed.filter { $0.range(of: words, options: [.caseInsensitive, .diacriticInsensitive]) != nil }
}

// --- Actualizar las listas ---

let listsPrepareText = "Preparando listas…"
let listsAskingText = "Pidiendo permiso…"
let listsApplyingText = "Aplicando listas…"

/// Las dos partes del paso con la contraseña de macOS: pedirla a macOS y aplicar de verdad.
enum ListsApplyPhase: Equatable { case asking, applying }

/// Qué sigue después de preparar las listas nuevas: aplicar con la contraseña de macOS, avisar que no hay nada nuevo o
/// decir por qué no se pudo. Un error nunca pide la contraseña.
enum ListsNext: Equatable {
  case apply(stage: String)
  case done(message: String)
  case failed(message: String)
}

func listsNext(_ step: UpdateStep) -> ListsNext {
  guard step.ok else {
    return .failed(message: step.message.isEmpty ? "No se pudo preparar la actualización de las listas." : step.message)
  }
  guard !step.stage.isEmpty else {
    return .done(message: step.message.isEmpty ? "No hay listas nuevas." : step.message)
  }
  return .apply(stage: step.stage)
}

/// Lo que se dice si no se aplicaron las listas. nil si salió bien.
func listsApplyProblem(_ result: ChangeResult) -> String? {
  switch result {
  case .done: return nil
  case .cancelled: return "No se actualizaron las listas: se canceló la contraseña."
  case .failed(let reason), .partly(let reason): return reason
  }
}

/// «1 entrada» o «8 entradas».
private func listsEntries(_ count: Int) -> String { count == 1 ? "1 entrada" : "\(count) entradas" }

/// El resumen de lo que cambió al actualizar: entradas nuevas y quitadas, y la fecha nueva.
func listsUpdateNote(before: ListsInfo?, after: ListsInfo?, now: Date, calendar: Calendar = .current) -> String {
  var old: [String: Int] = [:]
  for list in before?.lists ?? [] {
    if let count = list.count { old[list.name] = count }
  }
  let changes: [String] = (after?.lists ?? []).compactMap { list in
    guard let count = list.count, let was = old[list.name], was != count else { return nil }
    let delta = count - was
    return delta > 0
      ? "\(list.name): \(listsEntries(delta)) \(delta == 1 ? "nueva" : "nuevas")"
      : "\(list.name): \(listsEntries(-delta)) menos"
  }
  let when = (after?.updated ?? before?.updated).map {
    "La última actualización fue \(dayAndTime($0, now: now, calendar: calendar))."
  }
  let head = changes.isEmpty ? "Se actualizaron las listas." : joined(changes) + "."
  return [head, when].compactMap { $0 }.joined(separator: " ")
}

/// Lo que hace la página «Listas»: actualizar las listas con la contraseña de macOS, buscar un dominio y agregar o quitar
/// scripts permitidos. Las dependencias se pueden cambiar para probarla sin red ni contraseña.
final class ListsActions: ObservableObject {
  typealias Prepare = (_ name: String, _ then: @escaping (UpdateStep) -> Void) -> Void
  typealias Apply = (
    _ stage: String, _ phase: @escaping (ListsApplyPhase) -> Void, _ then: @escaping (ChangeResult) -> Void
  ) -> Void
  typealias Reload = (_ then: @escaping () -> Void) -> Void
  typealias Search = (_ query: String, _ then: @escaping (ListsSearch?) -> Void) -> Void
  typealias ChangeAllowed = (_ name: String, _ add: Bool, _ then: @escaping (String?) -> Void) -> Void

  @Published private(set) var isUpdating = false
  @Published private(set) var progress: String?
  @Published private(set) var note: String?
  @Published private(set) var problem: String?
  @Published private(set) var isSearching = false
  @Published private(set) var found: ListsSearch?
  @Published private(set) var searchProblem: String?
  @Published private(set) var isBusy = false
  @Published private(set) var allowedProblem: String?
  /// Lo que la persona escribió en los dos buscadores y en el campo para agregar un permiso.
  @Published var query = ""
  @Published var scriptQuery = ""
  @Published var newScript = ""

  private let monitor: Monitor
  private let clock: () -> Date
  private let prepare: Prepare
  private let apply: Apply
  private let reload: Reload
  private let searchFor: Search
  private let changeAllowed: ChangeAllowed

  /// Los closures son los del Monitor, menos en las pruebas.
  init(
    _ monitor: Monitor, now: @escaping () -> Date = { Date() }, prepare: Prepare? = nil, apply: Apply? = nil,
    reload: Reload? = nil, search: Search? = nil, changeAllowed: ChangeAllowed? = nil
  ) {
    self.monitor = monitor
    self.clock = now
    self.prepare = prepare ?? { name, then in monitor.prepareLists(name, then: then) }
    self.apply = apply ?? { stage, phase, then in monitor.applyLists(stage, phase: phase, then: then) }
    self.reload = reload ?? { then in monitor.loadLists(then: then) }
    self.searchFor = search ?? { query, then in monitor.searchLists(query, then: then) }
    self.changeAllowed = changeAllowed ?? { name, add, then in monitor.changeAllowed(name, add: add, then: then) }
  }

  /// Actualiza las cinco listas, o una sola: primero prepara sin permisos y, si hay cambios, pide la contraseña de macOS.
  func update(_ name: String = "") {
    guard !isUpdating else { return }
    let before = monitor.lists
    isUpdating = true
    problem = nil
    note = nil
    progress = listsPrepareText
    prepare(name) { [self] step in
      switch listsNext(step) {
      case .failed(let message):
        isUpdating = false
        progress = nil
        problem = message
      case .done(let message):
        isUpdating = false
        progress = nil
        note = message
        reload {}
      case .apply(let stage):
        progress = listsAskingText
        apply(stage, { [self] phase in
          progress = phase == .asking ? listsAskingText : listsApplyingText
        }) { [self] result in
          isUpdating = false
          progress = nil
          if let reason = listsApplyProblem(result) {
            problem = reason
          } else {
            note = listsUpdateNote(before: before, after: monitor.lists, now: clock())
          }
        }
      }
    }
  }

  /// Busca un dominio en las listas de esta Mac, sin red.
  func find(_ query: String) {
    let words = query.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !words.isEmpty, !isSearching else { return }
    isSearching = true
    searchProblem = nil
    searchFor(words) { [self] result in
      isSearching = false
      found = result
      if result == nil { searchProblem = Order.listsSearch(words).failure }
    }
  }

  /// Agrega un paquete a los scripts de instalación permitidos. Sin contraseña.
  func addAllowed(_ name: String) {
    let value = name.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !value.isEmpty else { return }
    change(value, add: true)
  }

  /// Agrega lo que está escrito en el campo y lo deja vacío.
  func addTyped() {
    let value = newScript.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !value.isEmpty else { return }
    addAllowed(value)
    newScript = ""
  }

  /// Quita un paquete de los scripts de instalación permitidos. Sin contraseña.
  func removeAllowed(_ name: String) { change(name, add: false) }

  private func change(_ name: String, add: Bool) {
    guard !isBusy else { return }
    isBusy = true
    allowedProblem = nil
    changeAllowed(name, add) { [self] reason in
      isBusy = false
      allowedProblem = reason
    }
  }
}

// --- Lo que la persona agrega o quita ---

struct ListChange: Equatable {
  enum Action: String { case add, remove }
  enum Kind: String { case domain, file }

  var action: Action
  var kind: Kind
  var value: String

  /// Como los recibe own-list.zsh.
  var words: [String] { [action.rawValue, kind.rawValue, value] }

  /// Lo que se confirma antes de que salga el cuadro de contraseña.
  var question: (title: String, text: String) {
    let password = " Si sigues, macOS puede pedirte la contraseña de tu Mac."  // la recuerda unos minutos
    switch (action, kind) {
    case (.add, .domain):
      return ("¿Bloquear \(value)?", "Tu Mac dejará de abrir \(value). No incluye sus subdominios." + password)
    case (.remove, .domain):
      return ("¿Dejar de bloquear \(value)?", "Tu Mac podrá abrir otra vez \(value)." + password)
    case (.add, .file):
      return ("¿Vigilar \(value)?", "mac-code-guard te avisará de cada cambio en \(value)." + password)
    case (.remove, .file):
      return ("¿Dejar de vigilar \(value)?", "mac-code-guard dejará de vigilar \(value)." + password)
    }
  }
}
