// Qué se avisa, y qué dice el menú. Decide con lo que lee Model.swift, y tampoco usa la pantalla.

import Foundation

// --- Avisos ---

/// Lo que está sin revisar y no se ha avisado con ese contenido.
func toNotify(open: OpenList, seen: Set<String>) -> [OpenEvent] { open.waiting.filter { !seen.contains($0.mark) } }

struct Notice: Equatable {
  var title: String
  var body: String
  var event: String?  // el que se elige en el registro al hacer clic
  fileprivate(set) var marks: Set<String> = []  // lo que queda por avisar si macOS no lo muestra
}

struct News {
  var notices: [Notice] = []
  var hasAlert = false  // hay que abrir la ventana de alerta
  var alerts: [GuardEvent] = []  // las que muestra. Vacío: no se pudo leer ninguna
}

/// Recuerda lo que ya avisó, para no repetirlo.
struct Announcer {
  private var seen: Set<String>
  private var alerts: Set<String> = []
  private var hidden: Set<String>?  // las escondidas que ya avisó, desde que hay alguna. nil: no hay ninguna

  /// Lo que se guarda para la próxima vez que se abra. Sin las alertas: cualquier programa puede escribirlo, y así
  /// ninguno las calla. Una que siga sin revisar avisa otra vez.
  var saved: [String] { seen.sorted() }

  init(saved: [String]) { seen = Set(saved) }

  /// `canNotify`: si macOS muestra los avisos. Cuando no, sale solo la ventana de las alertas, y lo demás se avisa
  /// cuando se pueda.
  mutating func news(
    _ open: OpenList, state: IconState, newVersion: String?, hidden: HiddenAlert? = nil, canNotify: Bool = true
  ) -> News {
    let groups = Dictionary(grouping: open.entries.values) { $0.event.level == .alerta }
    let marks = groups.mapValues { Set($0.map(\.mark)) }
    let known = seen.subtracting(marks[true] ?? []).union(alerts)
    // Al instalar, todo es nuevo: lo demás se avisa cuando termine.
    let new = toNotify(open: open, seen: known).filter { $0.event.level == .alerta || state != .setup && canNotify }
    var news = News(notices: new.map(Announcer.notice), hasAlert: new.contains { $0.event.level == .alerta })
    if new.count > 3 {
      news.notices = [Notice(
        title: countText(new), body: "Ábrelos en el registro.", marks: Set(news.notices.flatMap(\.marks)))]
    }
    if news.hasAlert { news.alerts = open.waiting.filter { $0.event.level == .alerta }.map(\.event) }

    // Una vez cada vez que pasa, y una más por cada alerta distinta. No se guarda: cualquiera podría callarla.
    let id = hidden?.event?.id
    if let hidden, self.hidden == nil || id.map(self.hidden!.contains) == false {
      (news.hasAlert, news.alerts) = (true, [hidden.event].compactMap { $0 })
      let unknown = Notice(title: "Alerta", body: "Hay una alerta y no se pudo leer su detalle. Abre el registro.")
      news.notices.insert(hidden.event.map(Announcer.notice) ?? unknown, at: 0)
    }
    self.hidden = hidden == nil ? nil : (self.hidden ?? []).union(id.map { [$0] } ?? [])

    if !open.damaged {  // lo que ya no está abierto avisará si vuelve
      seen.formIntersection((marks[false] ?? []).union(newVersion.map { [$0] } ?? []))
      alerts.formIntersection(marks[true] ?? [])
    }
    for item in new {
      if item.event.level == .alerta { alerts.insert(item.mark) } else { seen.insert(item.mark) }
    }
    if let newVersion, state != .setup, canNotify, seen.insert(newVersion).inserted {
      news.notices.append(Notice(
        title: updateTitle(newVersion), body: "Mira qué cambia en el registro.", event: updateId(newVersion),
        marks: [newVersion]))
    }
    if !canNotify { news.notices = [] }
    return news
  }

  /// macOS no mostró ese aviso. Las alertas no se repiten, porque salieron en su ventana.
  mutating func forget(_ notice: Notice) { seen.subtract(notice.marks) }

  private static func notice(_ item: OpenEvent) -> Notice {
    var notice = notice(item.event)
    notice.marks = [item.mark]
    return notice
  }

  private static func notice(_ event: GuardEvent) -> Notice {
    Notice(
      title: "\(event.level.rawValue.capitalized) · \(event.place)", body: oneLine(event.title, 200), event: event.id)
  }
}

// --- Menú ---

enum MenuAction: Equatable {
  case open(Section), check, checkUpdate, hideIcon, uninstall, showEvent(String), showUpdate(String), review([OpenEvent])
}

enum MenuLine: Equatable { case text(String), item(String, MenuAction), separator }

/// «Ya revisé el cambio» vale solo por los cambios que el menú muestra, con el contenido que tenían al abrirlo.
/// `canNotify` es falso si macOS no muestra los avisos.
func menuLines(
  _ summary: Summary, open: OpenList, update: Update, check: CheckState = .idle, advice: Advice? = nil,
  canNotify: Bool = true
) -> [MenuLine] {
  func short(_ text: String) -> String { oneLine(text, 70) }
  func show(_ item: OpenEvent) -> MenuLine { .item(short(item.event.title), .showEvent(item.event.id)) }
  var lines = [MenuLine.text(summary.message), .text("Última revisión completa: \(summary.lastCheck)")]
  // Qué hacer se lee en «Registro», debajo de la tabla.
  if let advice, !summary.message.contains(advice.title) { lines.append(.item(advice.title + "…", .open(.log))) }
  if summary.state == .setup { lines.append(.item("Ver qué falta…", .open(.overview))) }
  if !canNotify { lines.append(.text("macOS no está mostrando los avisos. Mira Ajustes › Notificaciones")) }
  lines.append(.separator)

  let all = open.waiting.filter { $0.event.level == .cambio }
  // Ese dice que busques en el registro lo que quizá se perdió: no se da por visto desde aquí.
  let lost = all.filter { $0.code == "pending_lost" }, changes = all.filter { $0.code != "pending_lost" }
  let listed = Array(changes.prefix(5))
  lines += listed.map(show)
  if changes.count > listed.count { lines.append(.text("y \(changes.count - listed.count) más en el registro")) }
  if !listed.isEmpty {
    let title = listed.count == 1 ? "Ya revisé el cambio" : "Ya revisé estos \(listed.count) cambios"
    lines.append(.item(title, .review(listed)))
  }
  lines += lost.map(show)
  if !all.isEmpty { lines.append(.separator) }

  if let version = update.newer(than: summary.version) {
    lines += [.item(updateTitle(version) + "…", .showUpdate(version)), .separator]
  } else if let error = update.error {
    lines += [.text(short("No se pudieron buscar actualizaciones: \(error)")), .separator]
  }
  var checkNow = MenuLine.item("Revisar ahora", .check)
  if case .asked = check { checkNow = .text("Revisando…") }
  return lines + [
    .item("Abrir mac-code-guard…", .open(.overview)), checkNow,
    .item("Buscar actualizaciones ahora", .checkUpdate), .separator,
    .item("Ocultar ícono", .hideIcon), .item("Desinstalar…", .uninstall),
  ]
}
