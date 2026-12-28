// Cómo está cada navegador, para «Recomendaciones». Tampoco usa la pantalla.
//
// Lo dicen dos archivos: browsers.json, que deja cada revisión completa, y open.json, con lo que sigue abierto. Los une la
// clave de cada hallazgo. Cualquier programa puede escribir en los dos, así que si no dicen lo mismo vale lo peor.

import Foundation

// --- Leer ---

let maxBrowsers = 256 << 10  // lo mismo que guarda store.py
let maxCount = 100_000       // perfiles o extensiones, como en browsers.py

/// browsers.json.
struct Browsers: Equatable {
  struct Finding: Equatable {
    var key, code, profile: String
  }
  struct Browser: Equatable {
    var name: String
    var profiles, extensions: Int
    var complete: Bool  // se leyó y se entendió todo
    var findings: [Finding]
  }

  var at: Date  // cuándo terminó la revisión
  var browsers: [Browser]
  var uncovered: [String]
}

extension Browsers.Finding: Decodable {
  enum CodingKeys: String, CodingKey { case key, code, profile }

  init(from decoder: Decoder) throws {
    let fields = try decoder.container(keyedBy: CodingKeys.self)
    key = try fields.requiredText(.key, limit: 64)
    code = try fields.requiredText(.code, limit: 64)
    guard let name = try fields.text(.profile, limit: 64) else { throw Damaged() }
    profile = oneLine(name.replacingOccurrences(of: "`", with: "'"), 64)  // entre ` va la letra de la Terminal
  }
}

extension Browsers.Browser: Decodable {
  enum CodingKeys: String, CodingKey { case name, profiles, extensions, complete, findings }

  init(from decoder: Decoder) throws {
    let fields = try decoder.container(keyedBy: CodingKeys.self)
    name = try fields.requiredText(.name, limit: 64)
    profiles = try fields.decode(Int.self, forKey: .profiles)
    extensions = try fields.decode(Int.self, forKey: .extensions)
    complete = try fields.decode(Bool.self, forKey: .complete)
    findings = try fields.decode([Browsers.Finding].self, forKey: .findings)
    guard [profiles, extensions].allSatisfy((0...maxCount).contains) else { throw Damaged() }
  }
}

extension Browsers: Decodable {
  enum CodingKeys: String, CodingKey { case at, browsers, uncovered }

  init(from decoder: Decoder) throws {
    let fields = try decoder.container(keyedBy: CodingKeys.self)
    at = Date(timeIntervalSince1970: Double(try fields.decode(Int.self, forKey: .at)))
    browsers = try fields.decode([Browser].self, forKey: .browsers)
    uncovered = try fields.decode([String].self, forKey: .uncovered)
    guard Set(browsers.map(\.name)).count == browsers.count, uncovered.allSatisfy({ $0.count <= 64 }) else { throw Damaged() }
  }
}

/// nil si falta o no se entiende: no hay una parte dañada que se pueda perdonar, porque la escribe un solo programa.
func parseBrowsers(_ contents: Contents) -> Browsers? {
  contents.data.flatMap { try? JSONDecoder().decode(Browsers.self, from: $0) }
}

// --- Los que se conocen ---

/// Un navegador de los que revisa browsers.py, con lo que dice su tabla `BROWSERS`, y la página de sus extensiones. Ninguna
/// dirección sale de un archivo.
struct KnownBrowser {
  let name, folder, app, id, systemFolder, page: String
  /// Cómo empieza un texto de la vigilancia que habla de él: con su nombre, o con un lugar suyo.
  fileprivate let names, places: [String]

  /// `helpers`: cómo se llama su programa auxiliar, que es el que se conecta, si no es como la app.
  init(
    _ name: String, _ folder: String, _ app: String, _ id: String, system: String = "", page: String, helpers: [String] = []
  ) {
    (self.name, self.folder, self.app, self.id, systemFolder, self.page) = (name, folder, app, id, system, page)
    // ps y lsof pueden cortar el nombre de un programa a 16 letras.
    let programs = ([name, app, app + " Helper"] + helpers).flatMap { [$0, String($0.prefix(16))] }
    names = [name + " "] + programs.map { $0 + " (" }
    let support = "/Library/Application Support/", shared = system.isEmpty ? folder : system
    let folders = ["~" + support + folder, support + shared, "/Library/" + shared]
    places = folders.flatMap { [$0 + "/", $0 + ": "] }
      + ["~/Library/Preferences/", managedPreferences].map { $0 + id + ".plist" }
  }
}

private let managedPreferences = "/Library/Managed Preferences/"

/// De memoria: no se pudieron comprobar en esas apps. Si no se sabe de cuál es «Browser Helper», la sección 2 escribe
/// «Arc o Dia». Antes de la 1.2.0 escribía «Browser».
private let chromeHelpers = ["Google Chrome Helper"], arcHelpers = ["Browser Helper", "Browser", "Arc o Dia"]

let knownBrowsers = [
  KnownBrowser("Chrome", "Google/Chrome", "Google Chrome", "com.google.Chrome", page: "chrome://extensions"),
  KnownBrowser(
    "Chrome Beta", "Google/Chrome Beta", "Google Chrome Beta", "com.google.Chrome.beta", page: "chrome://extensions",
    helpers: chromeHelpers),
  KnownBrowser(
    "Chrome Canary", "Google/Chrome Canary", "Google Chrome Canary", "com.google.Chrome.canary",
    page: "chrome://extensions", helpers: chromeHelpers),
  KnownBrowser("Chromium", "Chromium", "Chromium", "org.chromium.Chromium", page: "chrome://extensions"),
  KnownBrowser(
    "Brave", "BraveSoftware/Brave-Browser", "Brave Browser", "com.brave.Browser", page: "brave://extensions"),
  KnownBrowser(
    "Edge", "Microsoft Edge", "Microsoft Edge", "com.microsoft.Edge", system: "Microsoft/Edge",
    page: "edge://extensions"),
  KnownBrowser(
    "Arc", "Arc/User Data", "Arc", "company.thebrowser.Browser", page: "arc://extensions", helpers: arcHelpers),
  KnownBrowser("Vivaldi", "Vivaldi", "Vivaldi", "com.vivaldi.Vivaldi", page: "vivaldi://extensions"),
  KnownBrowser("Opera", "com.operasoftware.Opera", "Opera", "com.operasoftware.Opera", page: "opera://extensions"),
  KnownBrowser(
    "Dia", "Dia/User Data", "Dia", "company.thebrowser.dia", page: "chrome://extensions", helpers: arcHelpers),
]

/// Los que no revisa, y dónde los mira la persona.
private let otherBrowsers = [
  (name: "Firefox", text: "Mira sus extensiones en `about:addons`."),
  (name: "Safari", text: "Mira sus extensiones en Safari › Settings › Extensions."),
]

// --- Cómo está cada uno ---

struct BrowserState: Equatable {
  /// `good` es una promesa: con cualquier duda es `unknown`.
  enum State: Equatable { case good, review(Int), accepted, unknown, uncovered }

  let name: String
  let detail: [String]  // lo que va entre ` es una dirección
  let state: State

  /// Lo que copia el botón, que solo está si una línea dice que hay que ir ahí.
  var page: String? {
    guard case .review = state, let page = knownBrowsers.first(where: { $0.name == name })?.page else { return nil }
    return detail.contains { $0.contains("`\(page)`") } ? page : nil
  }

  /// Lo que lee VoiceOver.
  var spoken: String {
    ([name, state.text] + detail).joined(separator: ", ").replacingOccurrences(of: "`", with: "")
  }
}

extension BrowserState.State {
  var text: String {
    switch self {
    case .good: return "Cumple"
    case .review(let count): return count == 1 ? "Revisa 1 cosa" : "Revisa \(count) cosas"
    case .accepted: return "Aceptado"
    case .unknown: return "No se pudo revisar"
    case .uncovered: return "No se revisa"
    }
  }
}

/// Las secciones que solo hablan de los navegadores. En las demás también puede haber algo de uno.
private let browserSections: Set<Int?> = [6, 7, 12]

/// Con estos no hay nada que revisar en el navegador: dicen que algo no se vio, también después de marcarlos.
private let unseenCodes: Set = ["blocked", "damaged_browser_file", "check_failed"]

/// Por qué no se puede decir que un navegador cumple.
private enum Doubt {
  case permission, old, list, lost, unread

  /// nil: sin el permiso ya lo dice «Estado», y vale para todos.
  var text: String? {
    switch self {
    case .permission: return nil
    case .old: return "Falta una revisión completa reciente."
    case .list: return "No se pudo leer lo que está sin revisar."
    case .lost: return "En «Registro» hay algo de un navegador, y no se sabe de cuál."
    case .unread: return "Algo no se pudo leer. «Registro» dice qué."
    }
  }
}

/// Los de browsers.json, y también cualquiera que tenga algo sin revisar en `open`: quien cambie ese archivo no quita una
/// alerta. `canRead`: la vigilancia tiene el Acceso total al disco.
func browserStates(_ saved: Browsers?, _ open: OpenList, now: Date, canRead: Bool) -> [BrowserState] {
  var byKey: [String: Set<String>] = [:], byBrowser: [String: [OpenEvent]] = [:], lost: [OpenEvent] = []
  let here = Set(saved?.browsers.map(\.name) ?? [])
  for browser in saved?.browsers ?? [] where knownBrowsers.contains(where: { $0.name == browser.name }) {
    for finding in browser.findings { byKey[finding.key, default: []].insert(browser.name) }
  }
  let all = open.sorted.filter { $0.event.level != .info || $0.code == "check_failed" }
  for entry in all.prefix(maxEvents) {
    let owners = findOwners(entry.event, here: here).union(byKey[entry.key] ?? [])
    for owner in owners { byBrowser[owner, default: []].append(entry) }
    if owners.isEmpty && browserSections.contains(entry.event.section) { lost.append(entry) }
  }
  let doubt: Doubt? = !canRead ? .permission : !isRecent(saved, now) ? .old
    : open.damaged || open.isMissing || all.count > maxEvents ? .list  // una lista así no es de verdad
    : lost.isEmpty ? nil : lost.allSatisfy { unseenCodes.contains($0.code) } ? .unread : .lost

  return knownBrowsers.compactMap { known in
    let browser = saved?.browsers.first { $0.name == known.name }
    let row = describe(known, browser, byBrowser[known.name] ?? [], doubt)
    if browser == nil, case .review = row.state { return row }
    return browser == nil ? nil : row
  } + otherBrowsers.filter { saved?.uncovered.contains($0.name) == true }.map {
    BrowserState(name: $0.name, detail: [$0.text], state: .uncovered)
  }
}

/// Hasta 15 minutos: dos revisiones completas y un poco más. Una hora futura no demuestra nada.
private func isRecent(_ saved: Browsers?, _ now: Date) -> Bool {
  saved.map { (0...900).contains(now.timeIntervalSince($0.at)) } ?? false
}

// --- De quién es ---

/// De qué navegadores habla un hallazgo. El comienzo del texto lo escribe la vigilancia, pero después puede venir el nombre
/// que otro programa le puso a un archivo: si nombra a varios, es de todos. Vacío si no se sabe.
/// `here`: los de browsers.json. Solo sirve para elegir entre los que comparten el nombre de un programa: si no está ninguno,
/// es de todos, y así ese archivo no apaga la marca.
private func findOwners(_ event: GuardEvent, here: Set<String> = []) -> Set<String> {
  let detail = event.detail ?? "", sharing = longest(\.names, detail)
  if !sharing.isEmpty { return sharing.isDisjoint(with: here) ? sharing : sharing.intersection(here) }
  // De lo que no se pudo leer, a veces solo lo dice el título.
  var owners = Set([detail, event.title].flatMap(placeStarts).flatMap { longest(\.places, $0) })
  if browserSections.contains(event.section) {
    let text = detail as NSString, found = named.matches(in: detail, range: NSRange(location: 0, length: text.length))
    owners.formUnion(found.map { text.substring(with: $0.range(at: 1)) })
  }
  return owners
}

/// «… es para Chrome.» y «…, para Chrome: …», como lo escribe browsers.py.
private let named = try! NSRegularExpression(
  pattern: " para (" + knownBrowsers.map(\.name).joined(separator: "|") + ")(?=\\.|: )")

/// Los navegadores con el comienzo más largo de los que tiene ese texto: «Chrome Beta» también empieza con «Chrome».
private func longest(_ starts: KeyPath<KnownBrowser, [String]>, _ text: String) -> Set<String> {
  let found = knownBrowsers.flatMap { known in
    known[keyPath: starts].filter(text.hasPrefix).map { (name: known.name, size: $0.utf8.count) }
  }
  let most = found.map(\.size).max()
  return Set(found.filter { $0.size == most }.map(\.name))
}

/// El texto desde el lugar que nombra. Las políticas de una persona están en una carpeta más: también va sin ella.
private func placeStarts(_ text: String) -> [String] {
  let start = ["No se pudo leer ", "No se pudo revisar "].first(where: text.hasPrefix) ?? ""
  let place = String(text.dropFirst(start.count))
  guard place.hasPrefix(managedPreferences) else { return [place] }
  return [place, managedPreferences + place.dropFirst(managedPreferences.count).drop { $0 != "/" }.dropFirst()]
}

/// Algo que se encontró en un navegador, y no se sabe en cuál.
private func isLost(_ entry: OpenEvent) -> Bool {
  browserSections.contains(entry.event.section) && entry.event.level != .info && !unseenCodes.contains(entry.code)
    && findOwners(entry.event).isEmpty
}

/// Si algo de un navegador está sin revisar: enciende la marca de «Recomendaciones».
func hasBrowserWaiting(_ states: [BrowserState], _ open: OpenList) -> Bool {
  states.contains { if case .review = $0.state { return true } else { return false } } || open.waiting.contains(where: isLost)
}

// --- Lo que dice cada fila ---

/// Algo que se encontró en un navegador.
private struct Thing {
  var code: String
  var profile: String?  // nil: no se sabe
  var isGone = false  // una alerta que ya no se ve
}

private func describe(
  _ known: KnownBrowser, _ browser: Browsers.Browser?, _ entries: [OpenEvent], _ general: Doubt?
) -> BrowserState {
  let name = known.name, findings = browser?.findings ?? [], open = Set(entries.map(\.key))
  // Uno que no está en browsers.json no tiene perfiles: no quedó nada sin leer.
  let isUnread = browser.map { !$0.complete || $0.profiles == 0 } ?? false
    || findings.contains { unseenCodes.contains($0.code) } || entries.contains { unseenCodes.contains($0.code) }
  let doubt = general ?? (isUnread ? .unread : nil)

  let profiles = Dictionary(findings.map { ($0.key, $0.profile) }, uniquingKeysWith: { first, _ in first })
  func things(_ entries: [OpenEvent]) -> [Thing] {
    entries.map { Thing(code: $0.code, profile: profiles[$0.key], isGone: $0.event.state == .resolved) }
  }
  let entries = entries.filter { !unseenCodes.contains($0.code) }
  // Lo que encontró la revisión y no está abierto: todavía no se escribe, o alguien lo quitó.
  let missing = findings.filter { !open.contains($0.key) && !unseenCodes.contains($0.code) }
  let waiting = things(entries.filter { !$0.reviewed }) + missing.map { Thing(code: $0.code, profile: $0.profile) }
  // Un aviso que solo pedía mirarlo no es algo que no cumple.
  let accepted = things(entries.filter { $0.reviewed && ($0.event.level == .alerta || $0.code == "developer_mode") })

  let count = doubt == nil ? browser.map { [countText($0)] } ?? [] : [], why = [doubt?.text].compactMap { $0 }
  if !waiting.isEmpty {
    let detail = count + explain(waiting, known) + why
    return BrowserState(name: name, detail: detail, state: .review(waiting.count))
  }
  if doubt != nil { return BrowserState(name: name, detail: why, state: .unknown) }
  return BrowserState(name: name, detail: count + recall(accepted), state: accepted.isEmpty ? .good : .accepted)
}

/// «2 perfiles, 14 extensiones»
private func countText(_ browser: Browsers.Browser) -> String {
  let extensions = [0: "sin extensiones", 1: "1 extensión"][browser.extensions] ?? "\(browser.extensions) extensiones"
  return (browser.profiles == 1 ? "1 perfil" : "\(browser.profiles) perfiles") + ", " + extensions
}

/// Las dos cosas de las recomendaciones, y cuántas más hay.
private func split(_ things: [Thing]) -> (modes: [Thing], loose: [Thing], others: Int) {
  let modes = things.filter { $0.code == "developer_mode" }
  let loose = things.filter { $0.code == "unpacked_extension" && !$0.isGone }
  return (modes, loose, things.count - modes.count - loose.count)
}

/// Lo que está sin revisar. Solo dice cómo se arreglan las dos cosas de las recomendaciones: lo demás lo dice «Registro».
private func explain(_ things: [Thing], _ known: KnownBrowser) -> [String] {
  let (modes, loose, others) = split(things)
  var lines: [String] = []
  if !modes.isEmpty {
    // En Edge ese botón está en otro lado.
    let place = known.name == "Edge" ? "" : ", arriba a la derecha"
    lines.append("El modo desarrollador está encendido\(places(modes)). Se apaga en `\(known.page)`\(place).")
  }
  // A quien engañaron también le consta que la puso él: esa condición va siempre, como en la alerta.
  let asked = "en una entrevista, una oferta de trabajo o una página web, haz lo que dice «Registro». Si no, se"
  if loose.count == 1 {
    lines.append("Hay una extensión cargada desde una carpeta\(places(loose)). Si no la pusiste tú, o te la pidieron "
      + "\(asked) quita en `\(known.page)`.")
  } else if !loose.isEmpty {
    lines.append("Hay \(loose.count) extensiones cargadas desde una carpeta\(places(loose)). Si no las pusiste tú, o te las "
      + "pidieron \(asked) quitan en `\(known.page)`.")
  }
  if others > 0 {
    let what = lines.isEmpty ? others == 1 ? "qué es" : "qué son" : "qué es lo demás"
    lines.append("«Registro» dice \(what) y qué hacer.")
  }
  return lines
}

/// Lo que la persona ya marcó como revisado.
private func recall(_ things: [Thing]) -> [String] {
  let (modes, loose, others) = split(things)
  var lines = modes.isEmpty ? [] : ["El modo desarrollador está encendido, y lo aceptaste."]
  if loose.count == 1 {
    lines.append("Hay una extensión cargada desde una carpeta, y la aceptaste.")
  } else if !loose.isEmpty {
    lines.append("Hay \(loose.count) extensiones cargadas desde una carpeta, y las aceptaste.")
  }
  if others == 1 {
    lines.append("Hay una alerta que ya revisaste. «Registro» dice qué es.")
  } else if others > 1 {
    lines.append("Hay \(others) alertas que ya revisaste. «Registro» dice qué son.")
  }
  return lines
}

/// « en «Perfil 1» y «Trabajo»». Vacío si de alguna no se sabe el perfil, o si ese navegador tiene uno solo, sin nombre.
private func places(_ things: [Thing]) -> String {
  var names: [String] = []
  for thing in things {
    guard let name = thing.profile, !name.isEmpty else { return "" }
    if !names.contains(name) { names.append(name) }
  }
  let shown = names.prefix(names.count > 3 ? 2 : 3).map { "«\(oneLine($0, 40))»" }
  return " en " + joined(shown + (names.count > 3 ? ["\(names.count - 2) más"] : []))
}

/// Lo que va en lugar de las filas, si no hay ninguna. `hasReview`: ya terminó alguna revisión completa.
func browsersNote(
  _ saved: Browsers?, _ states: [BrowserState], _ open: OpenList, now: Date, hasReview: Bool
) -> String? {
  guard states.isEmpty else { return nil }
  let all = open.sorted.prefix(maxEvents)
  if all.contains(where: isLost) { return Doubt.lost.text }
  if all.contains(where: { browserSections.contains($0.event.section) && unseenCodes.contains($0.code) }) {
    return "No se pudieron revisar los navegadores. «Registro» dice por qué."
  }
  if saved == nil && !hasReview { return "Todavía no se revisan. Falta la próxima revisión completa." }
  return isRecent(saved, now) ? "No hay navegadores que revisar en esta Mac." : Doubt.old.text
}
