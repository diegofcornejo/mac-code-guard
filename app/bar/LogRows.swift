// Las filas de «Registro»: todo lo que pasó con un hallazgo, desde que aparece hasta que deja de verse, es una sola. La
// tabla está en LogTable.swift; esto se prueba sin pantalla.

import Foundation

struct LogRow: Identifiable, Equatable {
  var id: String               // el del primer evento de la fila
  var event: GuardEvent        // lo último que dijo mientras se veía
  var history: [GuardEvent]    // de lo más viejo a lo más nuevo, con las notas y el final
  var end: GuardEvent?
  var earlier: Date?, later: Date?  // cuándo aparecieron las filas vecinas de la misma clave
  var earlierLasted: Double?   // cuántos segundos se vio la anterior

  /// Cuándo apareció. nil: el registro ya no lo tiene, y la fila empieza por su final.
  var start: Date? { history[0].state == .resolved ? nil : history[0].ts }

  /// Cuántos segundos se vio. nil: sigue ahí, no se sabe cuándo apareció, o las horas no pueden ser.
  var lasted: Double? {
    guard let start, let end, end.ts >= start else { return nil }
    return end.ts.timeIntervalSince(start)
  }

  /// Lo último que dijo o su final, sin contar las notas.
  var last: GuardEvent { history.last { !$0.isNote } ?? event }

  func has(_ event: String) -> Bool { history.contains { $0.id == event } }

  fileprivate init(_ first: GuardEvent) {
    (id, event, history) = (first.id, first, [first])
    if first.state == .resolved { end = first }
  }

  /// Agrega un evento posterior de la misma clave. false: es de otra fila.
  fileprivate mutating func add(_ next: GuardEvent) -> Bool {
    if !next.isNote {
      guard end == nil, event.state == .open, next.state != .point else { return false }
      if next.state == .open {
        event = next
      } else {
        end = next
        // En el registro, el final trae lo último que decía el detalle, pero no «Qué hacer».
        (event.detail, event.action) = (next.detail ?? event.detail, next.action ?? event.action)
      }
    }
    history.append(next)
    return true
  }
}

/// Lo que escribe events.py: los títulos de lo que hizo la persona, y cómo empiezan los de dos finales.
private let noteWords = [
  "Marcado como revisado": "Lo marcaste como revisado", "Aceptado al instalar": "Lo aceptaste al instalar",
]
private let hiddenStart = "Ya no se avisa, porque lo aceptaste: "
private let unreviewedStart = "Ya no se ve, y nadie la revisó: "
private let endedStart = "Ya no se ve: "  // el mismo final, cuando ya no falta revisarla

extension GuardEvent {
  /// Lo que hizo la persona con un hallazgo. Va en la fila de ese hallazgo.
  var isNote: Bool { level == .info && state == .point && key != nil }
}

/// Recibe los eventos con el más nuevo primero, y las filas quedan igual. La hora y el lugar de una fila son los de su
/// `event`: que la persona la revise o que deje de verse no la mueve.
func groupEvents(_ events: [GuardEvent]) -> [LogRow] {
  var rows: [LogRow] = [], places: [Int] = []  // el lugar de cada fila es el que tiene su `event` entre los eventos
  var last: [String: Int] = [:]  // la última fila de cada clave
  for (place, event) in events.enumerated().reversed() {
    let before = event.key.flatMap { last[$0] }
    if let before, rows[before].add(event) {
      if rows[before].event.id == event.id { places[before] = place }
      continue
    }
    var row = LogRow(event)
    if let before, let start = row.start {
      (row.earlier, row.earlierLasted) = (rows[before].start, rows[before].lasted)
      rows[before].later = start
    }
    if let key = event.key, !event.isNote { last[key] = rows.count }
    rows.append(row)
    places.append(place)
  }
  return rows.indices.sorted { places[$0] < places[$1] }.map { rows[$0] }
}

// --- Textos ---

extension LogRow {
  /// Que una alerta deje de verse no quiere decir que se resolvió. Y lo aceptado sigue ahí.
  fileprivate var endWords: String {
    if end?.title.hasPrefix(hiddenStart) == true { return "Ya no se avisa: lo aceptaste" }
    return event.level == .alerta ? "Ya no se ve" : "Ya no está"
  }

  /// Qué pasó en cada evento de la historia.
  fileprivate var words: [String] {
    var before: GuardEvent?
    return history.map { event in
      if event.isNote { return noteWords[event.title] ?? oneLine(event.title, 200) }
      if event.state == .resolved { return endWords }
      defer { before = event }
      guard let before else { return "Apareció" }
      let isSame = (before.level, before.title, before.detail) == (event.level, event.title, event.detail)
      return isSame ? "Volvió a salir" : "Cambió lo que dice"
    }
  }

  /// Donde se busca.
  fileprivate func texts(_ open: OpenList) -> [String] {
    var shown = event
    shown.title = open.title(of: event, in: self)
    return [shown.heading, event.label, event.place] + words
      + history.flatMap { [open.title(of: $0, in: self), $0.detail, $0.action].compactMap { $0 } }
  }
}

/// Desde cuándo no se ve. nil si sigue ahí, o si su título ya lo dice porque la fila empieza por su final.
func secondLine(_ row: LogRow, now: Date) -> String? {
  guard let end = row.end, end.id != row.id else { return nil }
  if end.title.hasPrefix(hiddenStart) { return row.endWords }
  let isSameDay = Calendar.current.isDate(end.ts, inSameDayAs: row.event.ts)  // la fila ya dice cuál
  let time = isSameDay ? timeOfDay(end.ts) : dayAndTime(end.ts, now: now)
  return "\(row.endWords) desde \(time)" + (row.lasted.map { " (duró \(length($0)))" } ?? "")
}

private let maxStory = 100  // líneas: lo que cambia a cada rato no puede llenar la ventana

/// La historia de la fila. Vacía si solo pasó una cosa, porque la fila ya dice cuándo.
func storyLines(_ row: LogRow, now: Date) -> [(when: String, what: String)] {
  let story = Array(zip(row.history, row.words)), extra = max(0, story.count - maxStory)
  func line(_ event: GuardEvent, _ words: String) -> (when: String, what: String) { (when(event.ts, now: now), words) }
  var lines = story.prefix(1).map(line)
  if extra > 0 {
    lines.append(("…", "Hay \(extra) \(extra == 1 ? "evento" : "eventos") más en medio. «Exportar…» los guarda todos."))
  }
  lines += story.dropFirst(1 + extra).map(line)
  if let earlier = row.earlier {
    let lasted = row.earlierLasted.map { ", y duró \(length($0))" } ?? ""
    lines.append(("Antes", "También salió \(dayAndTime(earlier, now: now))\(lasted)"))
  }
  if let later = row.later { lines.append(("Después", "Volvió a salir \(dayAndTime(later, now: now))")) }
  return lines.count > 1 ? lines : []
}

/// La búsqueda no distingue mayúsculas ni tildes, y mira toda la historia, con los títulos como se ven.
func filterRows(_ rows: [LogRow], _ filter: LogFilter, _ open: OpenList, query: String) -> [LogRow] {
  let words = query.trimmingCharacters(in: .whitespacesAndNewlines)
  return rows.filter { row in
    guard filter == .all || filter.levels.contains(row.event.level) else { return false }
    return words.isEmpty || row.texts(open).contains {
      $0.range(of: words, options: [.caseInsensitive, .diacriticInsensitive]) != nil
    }
  }
}

/// El título y el texto de «Qué hacer». La acción de una alerta ya trae el suyo.
func actionParts(_ action: String) -> (title: String, text: String) {
  let urgent = "Haz esto ahora:"
  return action.hasPrefix(urgent + " ") ? (urgent, String(action.dropFirst(urgent.count + 1))) : ("Qué hacer:", action)
}

/// Lo que se copia para mandárselo a alguien: con las fechas completas, porque «Hoy» no le diría nada.
func copyText(_ row: LogRow, _ open: OpenList) -> String {
  let event = open.visible(row)
  let date = event.shown.formatted(Date.ISO8601FormatStyle(timeZone: .current).dateTimeSeparator(.space))
  let (title, text) = actionParts(event.action ?? ""), action = text.isEmpty ? "" : "\(title) \(text)"
  let story = storyLines(row, now: .distantFuture).map { "\($0.when) · \($0.what)" }.joined(separator: "\n")
  return ["\(event.label) · \(event.place) · \(date)\n\(event.heading)", event.detail ?? "", action, story]
    .filter { !$0.isEmpty }.joined(separator: "\n\n")
}

// --- Lo que falta revisar ---

extension OpenList {
  /// Lo que se marca como revisado con esa fila. nil si la lista no tiene lo mismo que se ve: marcaría otra cosa.
  func entry(for row: LogRow) -> OpenEvent? { entry(for: row.last) }

  /// Si falta que la persona revise esa fila. Lo dice la lista, y no el registro: antes, revisar no dejaba una nota.
  func isWaiting(_ row: LogRow) -> Bool {
    if let item = entry(for: row) { return !item.reviewed }
    // El registro se escribe antes que la lista, que puede tener todavía algo anterior de la fila. Si eso falta revisarlo,
    // la fila también. Si ya se revisó, no dice nada de lo que vino después.
    let older = row.history.lazy.compactMap { entry(for: $0) }.first
    if older?.reviewed == false { return true }
    // Lo pendiente de una que volvió a salir es de la fila nueva.
    guard row.event.level.rank < 3, row.later == nil else { return false }
    let last = row.last
    // Una nota dice que ya se revisó, menos si la lista tiene algo anterior: entonces es de eso.
    if row.history.last?.isNote == true { return last.state == .open && older != nil }
    if last.state == .open { return true }
    // Un cambio, o una alerta que terminó, sale de la lista al revisarlo. Si de ella falta algo, no se sabe.
    return isUnsure && (last.state == .point || last.title.hasPrefix(unreviewedStart))
  }

  /// Lo que se ve de la fila. De lo que terminó y no falta revisar no se dice qué hacer, ni que «nadie la revisó».
  func visible(_ row: LogRow) -> GuardEvent {
    var event = row.event
    guard row.end != nil, !isWaiting(row) else { return event }
    event.action = nil
    event.title = title(of: event, in: row)
    return event
  }

  /// El título de un evento de esa fila. Si ya no falta revisarla, no dice que «nadie la revisó».
  fileprivate func title(of event: GuardEvent, in row: LogRow) -> String {
    guard event.title.hasPrefix(unreviewedStart), !isWaiting(row) else { return event.title }
    return endedStart + event.title.dropFirst(unreviewedStart.count)
  }

  private var isUnsure: Bool { damaged || isMissing || waiting.contains { $0.code == "pending_lost" } }
}
