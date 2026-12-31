// Lo que la app lee y lo que decide con eso. Solo usa Foundation, para probarlo sin pantalla.
//
// Cualquier programa puede escribir en la carpeta de datos. Por eso cada archivo tiene un límite donde se lee, lo que
// no se entiende no detiene lo demás, y ningún texto de ahí se usa como orden ni se muestra como Markdown.

import Foundation

// --- Leer ---

let maxLog = 5 << 20      // lo mismo que guarda events.py
let maxOpen = 8 << 20
let maxSmall = 64 << 10
let maxText = 4000        // letras de cada texto, también como events.py
let maxEvents = 5000      // los que se muestran

enum Contents: Equatable {
  case missing, unreadable, data(Data)

  var data: Data? {
    if case .data(let data) = self { return data }
    return nil
  }
}

/// Un archivo normal que no pasa del límite. No sigue enlaces ni se queda esperando a una tubería.
func readContents(_ path: String, limit: Int) -> Contents {
  readFile(path) { file, size in size <= limit ? readBytes(file, from: 0, count: size) : nil }
}

/// El final de un archivo, desde donde empieza una línea.
func readTail(_ path: String, limit: Int) -> Contents {
  readFile(path) { file, size in
    guard let data = readBytes(file, from: max(0, size - limit), count: min(size, limit)) else { return nil }
    guard size > limit else { return data }
    return data.firstIndex(of: 0x0a).map { Data(data[($0 + 1)...]) } ?? Data()
  }
}

private func readFile(_ path: String, _ read: (Int32, Int) -> Data?) -> Contents {
  let file = open(path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC)
  guard file >= 0 else { return errno == ENOENT || errno == ENOTDIR ? .missing : .unreadable }
  defer { close(file) }
  var info = stat()
  guard fstat(file, &info) == 0, info.st_mode & S_IFMT == S_IFREG else { return .unreadable }
  return read(file, Int(info.st_size)).map { .data($0) } ?? .unreadable
}

private func readBytes(_ file: Int32, from start: Int, count: Int) -> Data? {
  var data = Data(count: count), done = 0
  while done < count {
    let size = data.withUnsafeMutableBytes { pread(file, $0.baseAddress! + done, count - done, off_t(start + done)) }
    if size < 0 && errno == EINTR { continue }
    guard size >= 0 else { return nil }
    if size == 0 { return data.prefix(done) }
    done += size
  }
  return data
}

/// Si es un archivo que se puede abrir, o no existe.
func canRead(_ path: String) -> Bool { readFile(path) { _, _ in Data() } != .unreadable }

/// Lo que dice un archivo. Lo lee otra vez solo si cambió.
final class WatchedFile<Value> {
  private let path: String
  private let parse: (Contents) -> Value
  private let read: (String) -> Contents
  private var last: (stamp: [Int], value: Value)?

  init(_ path: String, parse: @escaping (Contents) -> Value, read: @escaping (String) -> Contents) {
    (self.path, self.parse, self.read) = (path, parse, read)
  }

  func value() -> Value {
    let stamp = stamp(path)  // antes de leer: si cambia mientras tanto, la próxima vez se nota
    if let last, last.stamp == stamp { return last.value }
    let value = parse(read(path))
    last = (stamp, value)
    return value
  }
}

/// Cambia cada vez que se escribe el archivo. Vacío si no existe.
func stamp(_ path: String) -> [Int] {
  var info = stat()
  guard lstat(path, &info) == 0 else { return [] }
  let changes = [info.st_mtimespec, info.st_ctimespec].flatMap { [$0.tv_sec, $0.tv_nsec] }
  return [Int(info.st_dev), Int(bitPattern: UInt(info.st_ino)), Int(info.st_size)] + changes
}

// --- Textos ---

/// El texto sin caracteres de control ni invisibles, que pueden cambiar lo que se ve. report.py hace lo mismo.
func visible(_ text: String) -> String {
  func isHidden(_ letter: Unicode.Scalar) -> Bool {
    if letter.isASCII { return (letter.value < 32 && letter != "\n" && letter != "\t") || letter.value == 127 }
    switch letter.properties.generalCategory {
    case .control, .format, .surrogate, .privateUse, .unassigned, .lineSeparator, .paragraphSeparator: return true
    default: return false
    }
  }
  guard text.unicodeScalars.contains(where: isHidden) else { return text }
  return String(String.UnicodeScalarView(text.unicodeScalars.map { isHidden($0) ? "?" : $0 }))
}

/// El comienzo del texto en una sola línea.
func oneLine(_ text: String, _ limit: Int) -> String {
  let line = text.split(whereSeparator: \.isWhitespace).joined(separator: " ")
  let start = line.count <= limit ? line : line.prefix(limit - 1) + "…"
  // Una sola letra puede llevar miles de tildes, y taparía lo que tiene alrededor. Ninguna de verdad pasa de 8 signos.
  guard start.unicodeScalars.count > start.count else { return start }
  return start.map { String(String.UnicodeScalarView($0.unicodeScalars.prefix(8))) }.joined()
}

/// Una hora como las que entiende events.py, que usa `datetime.fromisoformat` de Python 3.9 y exige la zona. Son las
/// mismas, también las raras: si él guarda una entrada que la app no lee, la app no la mostraría.
func parseTime(_ text: String) -> Date? {
  let bytes = Array(text.utf8)
  func number(_ start: Int, _ digits: Int, until end: Int) -> Int? {
    let range = start..<start + digits
    guard range.upperBound <= end, bytes[range].allSatisfy({ (48...57).contains($0) }) else { return nil }
    return bytes[range].reduce(0) { $0 * 10 + Int($1) - 48 }
  }
  /// HH[:MM[:SS]][.mmm[mmm]]. Python perdona un signo de más al final de la hora.
  func clock(_ range: Range<Int>) -> (parts: [Int], fraction: Double)? {
    var parts = [0, 0, 0], next = range.lowerBound
    for index in parts.indices {
      guard let part = number(next, 2, until: range.upperBound) else { return nil }
      parts[index] = part
      next += 3
      if next >= range.upperBound { return (parts, 0) }
      if bytes[next - 1] == 46 { break }  // un punto
      guard bytes[next - 1] == 58 else { return nil }  // dos puntos
    }
    let digits = range.upperBound - next
    guard [3, 6].contains(digits), let part = number(next, digits, until: range.upperBound) else { return nil }
    return (parts, Double(part) / (digits == 3 ? 1e3 : 1e6))
  }

  guard bytes.count > 10, bytes[4] == 45, bytes[7] == 45, let year = number(0, 4, until: 10), year > 0,
    let month = number(5, 2, until: 10), (1...12).contains(month), let day = number(8, 2, until: 10) else { return nil }
  let isLeap = year % 4 == 0 && (year % 100 != 0 || year % 400 == 0)
  let days = [31, isLeap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
  guard (1...days[month - 1]).contains(day) else { return nil }

  // Cualquier letra separa la fecha de la hora. En UTF-8, su primer byte dice cuántos ocupa.
  let start = 11 + [0xc0, 0xe0, 0xf0].count { bytes[10] >= $0 }
  guard let sign = bytes[min(start, bytes.count)...].firstIndex(where: { $0 == 43 || $0 == 45 }),
    [5, 8, 15].contains(bytes.count - sign - 1),
    let time = clock(start..<sign), zip(time.parts, [24, 60, 60]).allSatisfy({ $0 < $1 }),
    let zone = clock(sign + 1..<bytes.count) else { return nil }
  func seconds(_ parts: [Int]) -> Int { parts.reduce(0) { $0 * 60 + $1 } }
  let offset = Double(seconds(zone.parts)) + zone.fraction
  guard offset < 86400 else { return nil }

  let past = year - 1, dayOfYear = days.prefix(month - 1).reduce(day - 1, +)
  let day1970 = past * 365 + past / 4 - past / 100 + past / 400 + dayOfYear - 719_162
  let local = Double(day1970 * 86400 + seconds(time.parts)) + time.fraction
  return Date(timeIntervalSince1970: bytes[sign] == 43 ? local - offset : local + offset)
}

// --- Eventos ---

enum Level: String, Codable {
  case alerta, aviso, cambio, actualizacion, info, limpio

  /// Lo más grave primero.
  var rank: Int { [.alerta, .aviso, .cambio].firstIndex(of: self) ?? 3 }

  func counted(_ number: Int) -> String { "\(number) \(rawValue)\(number == 1 ? "" : "s")" }
}

enum EventState: String, Codable { case open, point, resolved }

/// Una línea de events.jsonl.
struct GuardEvent: Codable, Identifiable, Equatable {
  var id: String
  var ts: Date
  var level: Level
  var section: Int?
  var title: String
  var detail: String?
  var action: String?
  var key: String?
  var state: EventState
  var count: Int?
  var until: Date?

  /// Un grupo de revisiones limpias va donde terminó.
  var shown: Date { until ?? ts }

  var heading: String { level == .limpio ? "Todo limpio: \(title)" : title }

  var label: String {
    switch level {
    case .actualizacion: return "ACTUALIZACIÓN"
    case .info: return "INFORMACIÓN"
    default: return level.rawValue.uppercased()
    }
  }

  var place: String {
    guard let section else { return level == .limpio ? "Revisión completa" : "mac-code-guard" }
    return sectionNames.indices.contains(section) ? sectionNames[section] : "Sección \(section)"
  }
}

/// Más cortos que los de report.py, porque van en una columna. La 0 es del propio programa.
let sectionNames = [
  "mac-code-guard", "Red", "Procesos", "Arranque automático", "Archivos de inicio", "Puentes del navegador",
  "Extensiones", "Contactos del navegador", "Archivos de malware", "Bloqueo de dominios", "Gestores de paquetes",
  "Otro malware y tareas", "Navegadores", "Proxy, DNS y certificados",
]

/// Lo que se le pide a la persona cuando algo cambió y no fue ella. Dice lo mismo que en advice.py.
let whoDidIt = "averigua qué programa lo hizo. Si no lo logras, trátalo como una alerta."

struct Damaged: Error {}

extension KeyedDecodingContainer {
  func text(_ key: Key, limit: Int = maxText) throws -> String? {
    guard let text = try decodeIfPresent(String.self, forKey: key) else { return nil }
    guard text.unicodeScalars.count <= limit else { throw Damaged() }
    return visible(text)
  }

  func requiredText(_ key: Key, limit: Int = maxText) throws -> String {
    guard let text = try text(key, limit: limit), !text.isEmpty else { throw Damaged() }
    return text
  }

  func date(_ key: Key) throws -> Date? {
    guard let text = try text(key) else { return nil }
    return try parseTime(text) ?? { throw Damaged() }()
  }
}

extension GuardEvent {
  init(from decoder: Decoder) throws {
    let fields = try decoder.container(keyedBy: CodingKeys.self)
    guard let time = try fields.date(.ts) else { throw Damaged() }
    ts = time
    id = try fields.requiredText(.id, limit: 64)
    level = try fields.decode(Level.self, forKey: .level)
    section = try fields.decodeIfPresent(Int.self, forKey: .section)
    title = try fields.requiredText(.title)
    detail = try fields.text(.detail)
    action = try fields.text(.action)
    key = try fields.text(.key, limit: 64)
    state = try fields.decode(EventState.self, forKey: .state)
    count = try fields.decodeIfPresent(Int.self, forKey: .count)
    until = try fields.date(.until)
  }
}

/// Con esto empiezan los identificadores que pone la app. Ninguno de un archivo puede: `visible` cambia ese carácter.
let ours = "\u{200b}"

/// Más nuevo primero. Ignora las líneas dañadas o a medio escribir.
func parseEvents(_ data: Data) -> [GuardEvent] {
  let decoder = JSONDecoder()
  var seen = Set<String>()  // con el identificador repetido queda el último que se escribió
  let events = data.split(separator: 0x0a).reversed().compactMap { try? decoder.decode(GuardEvent.self, from: $0) }
    .filter { seen.insert($0.id).inserted }
  return Array(newestFirst(events).prefix(maxEvents))
}

/// Entre dos de la misma hora, conserva el orden que traían.
private func newestFirst(_ events: [GuardEvent]) -> [GuardEvent] {
  events.enumerated().sorted { ($1.element.shown, $0.offset) < ($0.element.shown, $1.offset) }.map(\.element)
}

// --- Lo que sigue abierto ---

/// Una entrada de open.json.
struct OpenEvent: Equatable, Decodable {
  var event: GuardEvent
  var key: String
  var code: String
  var digest: String
  var reviewed: Bool

  /// Identifica lo que dice ahora: si cambia, hay que avisar otra vez.
  var mark: String { key + digest }

  enum CodingKeys: String, CodingKey { case key, code, digest, reviewed }

  init(from decoder: Decoder) throws {
    let fields = try decoder.container(keyedBy: CodingKeys.self)
    event = try GuardEvent(from: decoder)
    key = try fields.requiredText(.key)
    digest = try fields.requiredText(.digest)
    code = try fields.text(.code) ?? { throw Damaged() }()
    reviewed = try fields.decode(Bool.self, forKey: .reviewed)
    // Pide lo mismo que parse_entry, en events.py. Las dos primeras van como argumentos de una orden.
    guard [key, digest].allSatisfy({ $0.wholeMatch(of: #/[0-9a-f]{16}/#) != nil }),
      [.alerta, .aviso, .cambio, .info].contains(event.level),
      event.section != nil, event.detail != nil, event.action != nil else { throw Damaged() }
    // Una alerta que ya no se ve y que nadie revisó sigue pendiente. Lo demás, al terminar, sale de la lista.
    guard event.state != .resolved || event.level == .alerta && !reviewed else { throw Damaged() }
  }
}

/// Se ordena una sola vez, donde se lee: puede ser larga, y la ventana y los avisos la miran cada pocos segundos.
struct OpenList: Equatable {
  let entries: [String: OpenEvent]
  let damaged: Bool  // falta algo de lo que había
  let isMissing: Bool  // events.py la escribe siempre, aunque quede vacía: o se perdió, o no hubo ninguna revisión
  /// Lo que está sin revisar: lo más grave primero y, si es igual, lo más nuevo.
  let waiting: [OpenEvent]
  let sorted: [OpenEvent]  // todo, en ese mismo orden
  private let byEvent: [String: OpenEvent]

  init(entries: [String: OpenEvent] = [:], damaged: Bool = false, isMissing: Bool = false) {
    var ids = Set<String>()
    sorted = entries.values.sorted {
      ($0.event.level.rank, $1.event.shown, $0.key) < ($1.event.level.rank, $0.event.shown, $1.key)
    }.map { item in
      var item = item
      // Dos con el mismo identificador serían una sola fila, y se podría marcar como revisada la que no se ve.
      if !ids.insert(item.event.id).inserted { item.event.id = ours + item.key }
      return item
    }
    waiting = sorted.filter { !$0.reviewed && $0.event.level != .info }
    self.entries = Dictionary(uniqueKeysWithValues: sorted.map { ($0.key, $0) })
    byEvent = Dictionary(uniqueKeysWithValues: sorted.map { ($0.event.id, $0) })
    self.damaged = damaged
    self.isMissing = isMissing
  }

  /// La entrada de ese evento, si dice lo mismo que él: lo que se marca como revisado es siempre lo que se ve.
  func entry(for event: GuardEvent) -> OpenEvent? { byEvent[event.id].flatMap { $0.event == event ? $0 : nil } }
}

func parseOpen(_ contents: Contents) -> OpenList {
  struct Entry: Decodable {
    let value: OpenEvent?
    init(from decoder: Decoder) { value = try? OpenEvent(from: decoder) }
  }
  if contents == .missing { return OpenList(isMissing: true) }
  guard let data = contents.data, let raw = try? JSONDecoder().decode([String: Entry].self, from: data) else {
    return OpenList(damaged: true)
  }
  let good = raw.compactMapValues(\.value).filter { $0.key == $0.value.key }
  return OpenList(entries: good, damaged: good.count < raw.count)
}

/// El registro con lo que sigue abierto, aunque ya no esté en él. Lo que sí está conserva su lugar entre los del mismo
/// segundo: una nota va después de lo que revisa.
func mergeEvents(_ log: [GuardEvent], _ open: OpenList) -> [GuardEvent] {
  let current = open.sorted.prefix(maxEvents).map(\.event)
  var missing = Dictionary(uniqueKeysWithValues: current.map { ($0.id, $0) }), room = maxEvents - current.count
  let logged = log.compactMap { event in
    if let newer = missing.removeValue(forKey: event.id) { return newer }
    room -= 1
    return room >= 0 ? event : nil
  }
  return newestFirst(logged + current.filter { missing[$0.id] != nil })
}

// --- El estado ---

enum IconState: String { case ok, change, alert, setup, stale }

/// status.json. La hora es la de la última revisión, aunque no fuera completa.
struct GuardStatus: Equatable {
  var state: IconState
  var ts: Date?
  var fullTs: Date?
  var fda: Bool?  // si la vigilancia tiene Acceso total al disco. nil: no se sabe
  var incomplete: Bool
  var unchecked: Set<Int>  // las secciones que no se pudieron mirar la última vez que tocaba
}

/// nil si falta o no se entiende. Una parte dañada cuenta como que no se sabe.
func parseStatus(_ contents: Contents) -> GuardStatus? {
  guard let data = contents.data,
    let fields = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
    let state = (fields["state"] as? String).flatMap(IconState.init), state != .stale else { return nil }
  func date(_ name: String) -> Date? { (fields[name] as? String).flatMap(parseTime) }
  return GuardStatus(
    state: state, ts: date("ts"), fullTs: date("full_ts"), fda: fields["fda"] as? Bool,
    incomplete: fields["incomplete"] as? Bool != false, unchecked: parseUnchecked(data))
}

/// Si falta o no se entiende, todas, como en events.py. JSONDecoder no toma `true` por un 1.
private func parseUnchecked(_ data: Data) -> Set<Int> {
  struct Field: Decodable { let unchecked: [Int] }
  let found = (try? JSONDecoder().decode(Field.self, from: data)).map { Set($0.unchecked) }
  return found.flatMap { $0.isSubset(of: allSections) ? $0 : nil } ?? allSections
}

private let allSections = Set(1...13)

/// Las secciones de las que no se sabe nada. Si se perdió algo de la lista, todas: también se perdió lo que habían
/// encontrado. `unchecked_sections`, en events.py, hace lo mismo.
func uncheckedSections(_ status: GuardStatus, _ open: OpenList) -> Set<Int> {
  open.damaged || open.isMissing ? allSections : status.unchecked
}

let staleAfter = 660.0  // segundos: dos revisiones completas y un poco más

/// Una hora futura no demuestra nada.
func isRecent(_ time: Date?, now: Date) -> Bool {
  time.map { (0...staleAfter).contains(now.timeIntervalSince($0)) } ?? false
}

/// Si no hay una señal reciente de la vigilancia.
private func isStale(_ status: GuardStatus?, now: Date) -> Bool { !isRecent(status?.ts, now: now) }

/// Manda lo peor que digan el estado y la lista de lo abierto: cualquiera pudo cambiar uno de los dos. Una alerta gana
/// también a una vigilancia detenida, porque que se detenga no la resuelve; el mensaje dice las dos cosas.
func iconState(_ status: GuardStatus?, open: OpenList = OpenList(), now: Date) -> IconState {
  let waiting = open.waiting
  if status?.state == .alert || waiting.first?.event.level == .alerta { return .alert }
  guard let status, !isStale(status, now: now) else { return .stale }
  if status.state == .setup { return .setup }
  return status.state == .ok && !status.incomplete && waiting.isEmpty && !open.damaged ? .ok : .change
}

/// Oculto vuelve solo cuando hay algo que mirar: una alerta, o que nadie está vigilando.
func showsIcon(hidden: Bool, _ state: IconState) -> Bool { !hidden || state == .alert || state == .stale }

/// Una alerta que está en el estado y no se ve en open.json, porque está dañado o porque alguien la quitó.
struct HiddenAlert: Equatable {
  var event: GuardEvent?  // la más nueva que sigue abierta según el registro, si se puede leer
}

func findHiddenAlert(_ status: GuardStatus?, _ open: OpenList, log: @autoclosure () -> [GuardEvent]) -> HiddenAlert? {
  guard status?.state == .alert, open.waiting.first?.event.level != .alerta else { return nil }
  var keys = Set(open.entries.keys)  // lo que está en la lista no está escondido, y puede estar revisado
  // De cada clave cuenta lo último que se escribió.
  return HiddenAlert(event: log().first {
    keys.insert($0.key ?? $0.id).inserted && $0.level == .alerta && $0.state == .open
  })
}

/// «a, b y c»
func joined(_ parts: [String]) -> String {
  [parts.dropLast().joined(separator: ", "), parts.last ?? ""].filter { !$0.isEmpty }.joined(separator: " y ")
}

/// «2 alertas, 1 aviso y 1 cambio sin revisar»
func countText(_ waiting: [OpenEvent]) -> String {
  let parts = [Level.alerta, .aviso, .cambio].compactMap { level in
    let number = waiting.count { $0.event.level == level }
    return number > 0 ? level.counted(number) : nil
  }
  return joined(parts) + " sin revisar"
}

// --- La espera ---

let waitChoices = [1, 3, 7, 14, 30]

/// Cuántos días esperan npm, pnpm, bun y yarn antes de instalar una versión recién publicada.
struct Wait: Equatable {
  var days: Int? = 7  // nil: el archivo está dañado
  var changed: Date?  // nil: la persona nunca eligió

  /// Si una revisión completa que terminó a esa hora ya miró este número.
  func isSeen(by fullTs: Date?) -> Bool {
    guard let changed else { return true }
    return fullTs.map { $0 > changed } ?? false
  }
}

/// La espera, con cuándo la vio la app por primera vez. La hora del archivo puede ser del futuro, si se corrigió el reloj de la
/// Mac, y si alguien lo borró no hay ninguna.
struct SeenWait {
  private var last: Wait?, shown = Wait()

  /// `read` es lo que se acaba de leer, y `now`, la hora después de leerlo.
  mutating func update(_ read: Wait, now: Date) -> Wait {
    if read != last {
      let isSame = read.changed == nil && (last == nil || last?.days == read.days)  // sin el archivo son 7
      shown = Wait(days: read.days, changed: isSame ? shown.changed : read.changed ?? now)
      last = read
    }
    // Aunque el archivo sea el mismo: el reloj se pudo corregir después de verlo.
    if let changed = shown.changed, changed > now { shown.changed = now }
    return shown
  }
}

/// Lo mismo que `days_text`, en wait_days.py y en common.zsh.
func daysText(_ days: Int) -> String { days == 1 ? "1 día" : "\(days) días" }

/// Lo que se ve arriba en la ventana y en el menú.
struct Summary: Equatable {
  var state = IconState.stale
  var message = ""
  var lastCheck = ""
  var version: String?
}

/// El mensaje se arma aquí y no se copia de status.json, para que siempre diga lo mismo que el ícono. `browserWatch`: el
/// Acceso total al disco solo hace falta para «Vigilar tu navegador»; apagada, no se nombra.
func summarize(
  _ status: GuardStatus?, open: OpenList, version: String?, wait: Wait, now: Date, browserWatch: Bool = false
) -> Summary {
  let state = iconState(status, open: open, now: now), waiting = open.waiting
  let count = countText(waiting) + (open.damaged ? ", y hay algo más que no se puede leer" : "")
  let damaged = "la lista de lo que falta revisar está dañada"
  var message: String
  switch state {
  case .ok: message = calmText(status, open, wait, now: now)
  case .stale: message = stoppedText(status)
  case .setup: message = "Falta terminar la instalación"
  case .alert:
    message = waiting.first?.event.level == .alerta ? count
      : open.damaged ? "Hay una alerta, pero \(damaged)" : "Falta confirmar si una alerta sigue abierta"
    if isStale(status, now: now) { message += ". " + stoppedText(status) }
  case .change:
    message = "Una revisión quedó incompleta"
    if status?.fda == false && browserWatch { message += ": falta el permiso de Acceso total al disco" }
    if open.damaged { message = damaged.prefix(1).capitalized + damaged.dropFirst() }
    if !waiting.isEmpty { message = count }
  }
  return Summary(state: state, message: message, lastCheck: ago(status?.fullTs, now: now), version: version)
}

/// Sin nada por revisar: todas las alertas de la lista están revisadas. Dice lo mismo que events.py, que no sabe cuánto
/// tiempo pasa después de guardar ni qué filas quedan en duda.
private func calmText(_ status: GuardStatus?, _ open: OpenList, _ wait: Wait, now: Date) -> String {
  let alerts = open.entries.values.count { $0.event.level == .alerta }
  if alerts > 0 {
    let still = alerts == 1 ? "sigue abierta 1 alerta" : "siguen abiertas \(alerts) alertas"
    return "Nada nuevo: \(still) que ya revisaste"
  }
  guard let status, isRecent(status.fullTs, now: now) else { return "Nada nuevo: falta una revisión completa reciente" }
  // Marcar el aviso de una parte que no se pudo mirar no hace que se haya mirado.
  let isWhole = uncheckedSections(status, open).isEmpty && wait.days != nil
    && ProtectionRow.Kind.allCases.allSatisfy { $0.unseen(in: open).isEmpty }
  if !isWhole { return "Nada nuevo: hay partes que no se pudieron revisar" }
  return wait.isSeen(by: status.fullTs) ? "Todo limpio" : "Nada nuevo: falta revisar la espera que elegiste"
}

private func stoppedText(_ status: GuardStatus?) -> String {
  status?.ts == nil ? "Sin datos: la vigilancia no está corriendo" : "La vigilancia parece detenida"
}

/// Lo que la ventana explica debajo de la tabla cuando algo no anda, con qué hacer.
struct Advice: Equatable {
  enum Kind { case stopped, slow }

  var kind = Kind.stopped  // detenida, no contesta o no se pueden leer sus datos. `slow`: funciona, y está tardando
  var title: String
  var reason: String
  var action: String
}

/// Si no ha dado señales desde un pedido que ya debía contestar. Escribe `ts` en cada vuelta, aunque no sea completa.
func isSilent(_ status: GuardStatus, _ check: CheckState) -> Bool {
  guard let sign = status.ts else { return false }
  switch check {
  case .idle: return false
  case .asked(_, let first): return first.map { sign < $0 } ?? false
  case .unanswered(let asked, _): return sign < asked
  }
}

/// `unreadable` son los archivos de datos que no se pueden leer.
func findAdvice(_ status: GuardStatus?, check: CheckState, unreadable: [String], now: Date) -> Advice? {
  let title = (unreadable.count > 1 ? "No se pueden leer " : "No se puede leer ")
    + joined(unreadable.map { "«\($0)»" })
  let remove = (unreadable.count > 1 ? "quítalos" : "quítalo")
    + " de «~/Library/Application Support/MacCodeGuard» y pulsa «Revisar ahora»."
  if unreadable.contains("status.json") {
    return Advice(title: title, reason: "No se sabe si tu Mac se está revisando.", action: remove)
  }
  if isStale(status, now: now) {
    return Advice(
      title: stoppedText(status), reason: "Tu Mac no se está revisando.",
      action: "reiníciala. Si sigue igual, vuelve a instalar mac-code-guard.")
  }
  if !unreadable.isEmpty {
    let reason = status?.incomplete == true ? "Las revisiones quedan incompletas." : "Puede faltar algo sin revisar."
    return Advice(title: title, reason: reason, action: remove)
  }
  guard case .unanswered = check, let status else { return nil }
  if isSilent(status, check) {
    return Advice(
      title: "La vigilancia no respondió", reason: "No ha revisado nada desde que se lo pediste.",
      action: "pulsa «Revisar ahora» otra vez. Si se repite, reinicia tu Mac o vuelve a instalar mac-code-guard.")
  }
  // `incomplete` puede ser de la revisión anterior: no se sabe si la que se pidió ya terminó.
  return status.incomplete
    ? Advice(
      kind: .slow, title: "La revisión está tardando o quedó incompleta",
      reason: "La vigilancia sigue funcionando, pero todavía no guardó una revisión completa.",
      action: "espera unos minutos. Si sigue igual, mira si el disco está lleno y pulsa «Revisar ahora» otra vez.")
    : Advice(
      kind: .slow, title: "La revisión está tardando", reason: "La vigilancia sigue funcionando.",
      action: "espera unos minutos.")
}

// --- Fechas ---

func ago(_ date: Date?, now: Date) -> String {
  guard let date, date <= now else { return "sin datos" }
  let seconds = now.timeIntervalSince(date)
  return seconds < 60 ? "hace un momento" : "hace \(length(seconds))"
}

/// «menos de 1 min», «59 min», «23 h», «3 días»
func length(_ seconds: Double) -> String {
  let minutes = Int(seconds) / 60, days = minutes / 1440
  if minutes == 0 { return "menos de 1 min" }
  if minutes < 60 { return "\(minutes) min" }
  return days == 0 ? "\(minutes / 60) h" : daysText(days)
}

/// «Hoy 10:42:15», «Ayer 18:20:11», «20 dic 09:00:00»
/// `inTable`: en la tabla, la de otro año no cabe en una línea, y la hora va debajo.
func when(_ date: Date, now: Date, calendar: Calendar = .current, inTable: Bool = false) -> String {
  let day = pattern(date, now, calendar, today: "'Hoy'", yesterday: "'Ayer'")
  return write(date, day + (inTable && day.hasSuffix("yyyy") ? "\n" : " ") + "HH:mm:ss", calendar)
}

/// En medio de una frase: «hoy a las 10:42», «ayer a las 18:20», «el 20 dic a las 09:00»
func dayAndTime(_ date: Date, now: Date, calendar: Calendar = .current) -> String {
  write(
    date, pattern(date, now, calendar, today: "'hoy'", yesterday: "'ayer'", start: "'el' ") + " 'a las' HH:mm", calendar)
}

/// «hoy 10:42», «el 18 dic 2026»
func dayOrTime(_ date: Date, now: Date, calendar: Calendar = .current) -> String {
  write(date, calendar.isDate(date, inSameDayAs: now) ? "'hoy' HH:mm" : "'el' d MMM yyyy", calendar)
}

/// «las 10:42»
func timeOfDay(_ date: Date, calendar: Calendar = .current) -> String { write(date, "'las' HH:mm", calendar) }

/// Cómo se escribe el día. El año solo va si es otro.
private func pattern(
  _ date: Date, _ now: Date, _ calendar: Calendar, today: String, yesterday: String, start: String = ""
) -> String {
  if calendar.isDate(date, inSameDayAs: now) { return today }
  let before = calendar.date(byAdding: .day, value: -1, to: now)
  if let before, calendar.isDate(date, inSameDayAs: before) { return yesterday }
  return start + (calendar.isDate(date, equalTo: now, toGranularity: .year) ? "d MMM" : "d MMM yyyy")
}

private func write(_ date: Date, _ pattern: String, _ calendar: Calendar) -> String {
  let formatter = DateFormatter()
  formatter.locale = Locale(identifier: "es")
  formatter.calendar = calendar
  formatter.timeZone = calendar.timeZone
  formatter.dateFormat = pattern
  return formatter.string(from: date)
}

/// «Revisar ahora»: desde que se pide hasta que la vigilancia termina una revisión completa posterior.
/// `first` es el primero de los pedidos anteriores después de los que no dio ninguna señal.
enum CheckState: Equatable {
  case idle, asked(Date, first: Date? = nil), unanswered(Date, first: Date? = nil)

  func next(lastCheck: Date?, now: Date) -> CheckState {
    let time: Date, first: Date?
    switch self {
    case .idle: return .idle
    case .asked(let asked, let before), .unanswered(let asked, let before): (time, first) = (asked, before)
    }
    guard time <= now else { return .idle }  // el reloj volvió atrás: esa hora ya no demuestra nada
    // status.json no guarda fracciones de segundo.
    if let lastCheck, lastCheck.timeIntervalSince1970 >= time.timeIntervalSince1970.rounded(.down) { return .idle }
    return now.timeIntervalSince(time) > 60 ? .unanswered(time, first: first) : self
  }

  /// Al pulsar otra vez: eso no demuestra que la vigilancia funcione.
  func askAgain(_ status: GuardStatus?, now: Date) -> CheckState {
    let before: [Date?]
    switch self {
    case .idle: before = []
    case .asked(_, let first): before = [first]
    case .unanswered(let asked, let first): before = [first, asked]
    }
    let sign = status?.ts ?? .distantPast
    return .asked(now, first: before.compactMap { $0 }.first { sign < $0 })
  }
}

// --- La ventana ---

enum LogFilter: CaseIterable {
  case all, alerts, warnings, changes, info

  var levels: [Level] {
    switch self {
    case .all: return []
    case .alerts: return [.alerta]
    case .warnings: return [.aviso]
    case .changes: return [.cambio]
    case .info: return [.info, .limpio, .actualizacion]
    }
  }

  func label(count: Int) -> String {
    let names: [LogFilter: String] = [.alerts: "Alertas", .warnings: "Avisos", .changes: "Cambios"]
    guard let name = names[self] else { return self == .all ? "Todo" : "Información" }
    return count > 0 ? "\(name) \(count)" : name
  }
}

/// Lo que se dice debajo de la tabla cuando no se ve todo.
func tableNote(count: Int, logIsDamaged: Bool) -> String? {
  if logIsDamaged { return count > 0 ? "El registro no se puede leer: solo se ve lo que sigue abierto." : nil }
  return count == maxEvents ? "Se ven los \(maxEvents) eventos más recientes. «Exportar…» los guarda todos." : nil
}

/// El evento cuya fila queda elegida en la ventana, o nil si ninguna. Si la persona no eligió, la más importante.
func pickEvent(
  _ chosen: String?, in events: [GuardEvent], rows: [LogRow], open: OpenList, hidden: HiddenAlert?, state: IconState,
  justStopped: Bool
) -> String? {
  let event = chosen.flatMap { findEvent($0, in: events) }
  // Con la vigilancia detenida, un «Todo limpio» de antes haría creer que todo está bien.
  if let chosen, !(justStopped && event?.level == .limpio) { return event?.id ?? chosen }
  return open.waiting.first?.event.id ?? hidden?.event?.id ?? (state == .stale ? nil : rows.first?.event.id)
}

/// Las secciones que la vigilancia revisa cada 10 segundos. Las demás, cada 5 minutos.
let quickSections: Set = [1, 2, 4]

/// Quién lo encontró. nil en lo que no sale de una revisión.
func source(_ event: GuardEvent) -> String? {
  guard let section = event.section, section > 0, event.level.rank < 3, event.state != .resolved else { return nil }
  return "lo detectó la vigilancia, que revisa cada \(quickSections.contains(section) ? "10 segundos" : "5 minutos")"
}

// --- Lo instalado ---

/// La app no se conecta a internet: esta dirección la abre el navegador.
let projectAddress = "https://github.com/diegofcornejo/mac-code-guard"

/// La versión, y el commit del clon con el que se compiló.
struct Build: Equatable {
  var version: String?
  var commit: String?  // las 40 letras. nil: no se sabe, y no se muestra nada de lo que diga el archivo
  var isChanged = false  // el clon tenía cambios: ese commit no es lo que está instalado

  /// El commit vale solo con la forma exacta que escribe build.zsh, como en install-root.zsh y en `--version`.
  init(version: Contents, commit: Contents) {
    self.version = version.data.map { visible(oneLine(String(decoding: $0, as: UTF8.self), 20)) }
    let text = commit.data.map { String(decoding: $0, as: UTF8.self) } ?? ""
    guard let found = text.wholeMatch(of: #/([0-9a-f]{40})(-dirty)?\n/#) else { return }
    self.commit = String(found.1)
    isChanged = found.2 != nil
  }

  var short: String? { commit.map { $0.prefix(7) + (isChanged ? ", con cambios" : "") } }

  var link: URL? { isChanged ? nil : commit.flatMap { URL(string: "\(projectAddress)/commit/\($0)") } }
}

// --- Versiones nuevas ---

/// update.json, de check-update.zsh.
struct Update: Equatable {
  var version: String?
  var summary: String?
  var error: String?
  var checked: Date?  // la última búsqueda que salió bien

  /// La versión, si es más nueva que la instalada.
  func newer(than installed: String?) -> String? {
    guard let version, let found = Update.numbers(version), let current = Update.numbers(installed ?? "") else {
      return nil
    }
    return current.lexicographicallyPrecedes(found) ? version : nil
  }

  /// Si una búsqueda reciente que salió bien no encontró otra más nueva. Una hora futura no demuestra nada.
  func isNewest(_ installed: String?, now: Date) -> Bool {
    guard error == nil, newer(than: installed) == nil, let checked,
      (0..<48 * 3600).contains(now.timeIntervalSince(checked))
    else { return false }
    return [version, installed].allSatisfy { Update.numbers($0 ?? "") != nil }
  }

  private static func numbers(_ version: String) -> [Int]? {
    guard version.wholeMatch(of: #/[0-9]{1,4}(\.[0-9]{1,4}){2}/#) != nil else { return nil }
    return version.split(separator: ".").compactMap { Int($0) }
  }
}

func parseUpdate(_ contents: Contents) -> Update {
  let raw = contents.data.flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any] ?? [:]
  func text(_ name: String) -> String? {
    (raw[name] as? String).map { visible(String($0.unicodeScalars.prefix(maxText))) }
  }
  return Update(
    version: text("version"), summary: text("summary"), error: text("error"),
    checked: text("checked").flatMap(parseTime))
}

/// El identificador del evento que la app agrega para una versión nueva.
func updateId(_ version: String) -> String { ours + "update-" + version }

func updateTitle(_ version: String) -> String { "Hay una versión nueva (\(version))" }

/// El evento del registro que habla de esa versión.
func updateEvent(in events: [GuardEvent], _ version: String) -> GuardEvent? {
  events.first { $0.level == .actualizacion && $0.title.contains("(\(version))") }
}

/// Con la versión nueva, aunque alguien haya borrado el registro.
func addUpdate(_ events: [GuardEvent], _ update: Update, installed: String?, now: Date) -> [GuardEvent] {
  guard let version = update.newer(than: installed), updateEvent(in: events, version) == nil else { return events }
  return newestFirst(events + [GuardEvent(
    id: updateId(version), ts: now, level: .actualizacion, title: updateTitle(version), detail: update.summary,
    action: "Para instalarla, abre mac-code-guard y pulsa «Instalar».", state: .point)])
}

/// El evento con ese identificador o, si es de una versión nueva, el que habla de ella.
func findEvent(_ id: String, in events: [GuardEvent]) -> GuardEvent? {
  if let event = events.first(where: { $0.id == id }) { return event }
  let start = updateId("")
  return id.hasPrefix(start) ? updateEvent(in: events, String(id.dropFirst(start.count))) : nil
}

// --- Vigilar tu navegador ---

/// Lo que contesta `browser_watch.py state`: «on» u «off». nil si dijo otra cosa: no se sabe. Como en
/// browser_watch.py, solo «on» está encendida, y sin el archivo está apagada.
func parseBrowserWatch(_ outcome: Outcome) -> Bool? { parseSwitch(outcome) }

func parseNpmGuardState(_ outcome: Outcome) -> Bool? { parseSwitch(outcome) }

private func parseSwitch(_ outcome: Outcome) -> Bool? {
  guard outcome.code == 0 else { return nil }
  switch outcome.output {
  case "on\n": return true
  case "off\n": return false
  default: return nil
  }
}

/// Cómo se ve la tarjeta «Cuida tu navegador» de «Recomendaciones». No cambia el ícono ni el estado de la app.
enum BrowserWatchCard: Equatable {
  case off  // apagada: no lee ningún navegador
  case on  // encendida, con el permiso de Acceso total al disco
  case needsPermission  // encendida y sin el permiso, o sin saber si lo tiene
}

/// `fda` es el de `status.json`. Sin saber si el permiso está, se pide: un ✓ sería haberlo dado por hecho.
func browserWatchCard(browserWatch: Bool, fda: Bool?) -> BrowserWatchCard {
  guard browserWatch else { return .off }
  return fda == true ? .on : .needsPermission
}

/// El paso a paso para dar el Acceso total al disco, como lo muestra la tarjeta. La app no puede darlo sola: se da en
/// Ajustes del Sistema.
let browserWatchSteps = [
  "Abre Ajustes del Sistema → Privacidad y seguridad → Acceso total al disco.",
  "Si mac-code-guard no está en la lista, agrégalo; si ya está, actívalo.",
  "Confirma con tu contraseña; si macOS pide salir y volver a abrir, hazlo.",
]

// --- Las listas de dominios ---

/// lists-check.json, de check-update.zsh: cuándo se buscaron listas nuevas y cuáles hay.
struct ListsCheck: Equatable {
  var checked: Date?
  var available: [String] = []  // las que cambiarían, en el orden de las cinco listas
  var error: String?
  var shas: [String: String] = [:]  // la huella que ofrece cada una, para saber si ya es la que vale
}

/// Una huella sha256 como la escriben lists_store.py y check-update.zsh. nil si no lo es.
func parseSha(_ value: Any?) -> String? {
  guard let found = value as? String, found.utf8.count == 64,
    found.utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) }) else { return nil }
  return found
}

/// Lo que dice lists-check.json. Sin el archivo, o dañado, no se sabe si hay listas nuevas: ni un ✓ ni una lista vacía.
func parseListsCheck(_ contents: Contents) -> ListsCheck {
  let raw = contents.data.flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any] ?? [:]
  func text(_ name: String) -> String? {
    (raw[name] as? String).map { oneLine(visible(String($0.unicodeScalars.prefix(maxText))), 200) }
  }
  let pending = raw["available"] as? [String: Any] ?? [:]
  let available = listNames.filter { pending[$0] is [String: Any] }
  var shas: [String: String] = [:]
  for name in available {
    if let entry = pending[name] as? [String: Any], let sha = parseSha(entry["sha256"]) { shas[name] = sha }
  }
  return ListsCheck(
    checked: text("checked").flatMap(parseTime),
    available: available,
    error: text("error").flatMap { $0.isEmpty ? nil : $0 },
    shas: shas)
}

/// Una fecha como «2026-12-29», sin hora ni zona: ese día a las 0:00 en el reloj de la Mac. nil si no es una fecha.
func parseDay(_ text: String) -> Date? {
  let parts = text.split(separator: "-", omittingEmptySubsequences: false)
  guard parts.count == 3, parts[0].count == 4, parts[1].count == 2, parts[2].count == 2,
    parts.allSatisfy({ $0.allSatisfy { letter in letter.isASCII && letter.isNumber } }),
    let year = Int(parts[0]), let month = Int(parts[1]), let day = Int(parts[2]),
    (1...12).contains(month), (1...31).contains(day) else { return nil }
  var calendar = Calendar(identifier: .gregorian)
  calendar.timeZone = .current
  guard let date = calendar.date(from: DateComponents(year: year, month: month, day: day)) else { return nil }
  let back = calendar.dateComponents([.year, .month, .day], from: date)  // el 30 de febrero no existe
  return back.year == year && back.month == month && back.day == day ? date : nil
}
