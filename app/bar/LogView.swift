// La sección «Registro»: los filtros, la tabla, que está en LogTable.swift, y el detalle.

import AppKit
import SwiftUI

// --- La vista ---

struct LogView: View {
  @ObservedObject var monitor: Monitor
  @ObservedObject var choice: LogChoice
  let actions: LogActions

  var body: some View {
    let found = filterRows(monitor.rows, .all, monitor.open, query: choice.query)
    let shown = filterRows(found, choice.filter, monitor.open, query: "")
    let now = Date()
    VStack(spacing: 0) {
      // El último aviso se marca aquí: lo que sigue no puede estar solo en «Estado».
      if let urgent = monitor.report.urgent, urgent.canFinish {
        UrgentBox(urgent: urgent, isFinishing: monitor.isFinishing, finish: actions.finishInstall)
          .padding(.horizontal, 14).padding(.top, 10)
      }
      toolbar(found).padding(.horizontal, 14).padding(.vertical, 8)
      Divider()
      LogTable(rows: shown, open: monitor.open, now: now, choice: choice)
        .frame(minHeight: LogTable.minHeight).overlay { if shown.isEmpty { empty } }
      if let note = tableNote(count: monitor.events.count, logIsDamaged: monitor.logIsDamaged) {
        Text(verbatim: note).font(.callout).foregroundStyle(.secondary).padding(6)
      }
      Divider()
      if let advice = monitor.advice { AdviceBox(advice: advice) }
      detail(choice.event.flatMap { event in shown.first { $0.has(event) } }, now)
        .layoutPriority(1)  // la tabla se queda con lo que sobra
    }
  }

  private func toolbar(_ found: [LogRow]) -> some View {
    RowOrTwo {
      Picker("Filtro", selection: $choice.filter) {
        ForEach(LogFilter.allCases, id: \.self) { filter in
          Text(verbatim: filter.label(count: filterRows(found, filter, monitor.open, query: "").count)).tag(filter)
        }
      }
      .pickerStyle(.segmented).labelsHidden().fixedSize()
      HStack(spacing: 8) {
        TextField("Buscar", text: $choice.query).textFieldStyle(.roundedBorder)
          .frame(minWidth: 60, idealWidth: 60, maxWidth: 150)
        Spacer(minLength: 0)
        Button("Exportar…", action: actions.export).fixedSize()
        Button("Borrar…", role: .destructive, action: actions.clear).fixedSize()
          .accessibilityLabel("Borrar registro…")
      }
    }
  }

  @ViewBuilder private var empty: some View {
    if monitor.logIsDamaged {
      Message(
        title: "El registro no se puede leer",
        text: "Es un enlace, no es un archivo o no se puede abrir. Si no lo cambiaste tú, \(whoDidIt)")
    } else if monitor.events.isEmpty {
      Message(
        title: "El registro está vacío", text: "Aquí sale lo que encuentra cada revisión, con lo más nuevo arriba.")
    } else {
      Message(title: "Nada coincide", text: "Prueba con otro filtro o con otra búsqueda.")
    }
  }

  @ViewBuilder private func detail(_ row: LogRow?, _ now: Date) -> some View {
    if let row {
      let item = monitor.open.entry(for: row)
      VStack(alignment: .leading, spacing: 8) {
        DetailText(event: monitor.open.visible(row), story: storyLines(row, now: now), now: now)
        HStack(spacing: 8) {
          Button("Copiar detalle") { actions.copy(row) }
          if let item, !item.reviewed, item.event.level != .info {
            Button(item.event.level == .alerta ? "Marcar como revisada" : "Marcar como revisado") { actions.review([item]) }
          }
        }
      }
      .padding(.horizontal, 14).padding(.vertical, 10)
      .frame(maxWidth: .infinity, alignment: .leading)
      .background(.quaternary.opacity(0.2))
    } else if monitor.advice == nil {
      Text("Elige un evento para ver el detalle.").foregroundStyle(.secondary).frame(maxWidth: .infinity).padding(14)
    }
  }
}

/// Las dos partes en una fila o, si no caben, en dos. ViewThatFits haría otro campo de búsqueda al pasar de una a dos,
/// y la persona dejaría de escribir en él: buscar cambia los números de los filtros, y con ellos el ancho.
private struct RowOrTwo: Layout {
  private let gap: CGFloat = 8

  func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout Void) -> CGSize {
    let sizes = subviews.map { $0.sizeThatFits(.unspecified) }, inOne = isOne(sizes, proposal.width)
    let heights = sizes.map(\.height)
    return CGSize(
      width: proposal.width ?? sizes.map(\.width).reduce(gap, +),
      height: inOne ? heights.max() ?? 0 : heights.reduce(gap, +))
  }

  func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout Void) {
    let sizes = subviews.map { $0.sizeThatFits(.unspecified) }, inOne = isOne(sizes, bounds.width)
    let first = sizes[0], x = inOne ? first.width + gap : 0
    subviews[0].place(at: bounds.origin, proposal: ProposedViewSize(first))
    subviews[1].place(
      at: CGPoint(x: bounds.minX + x, y: bounds.minY + (inOne ? 0 : first.height + gap)),
      proposal: ProposedViewSize(width: bounds.width - x, height: sizes[1].height))
  }

  private func isOne(_ sizes: [CGSize], _ width: CGFloat?) -> Bool {
    width.map { sizes.map(\.width).reduce(gap, +) <= $0 } ?? true
  }
}

/// Lo que pida su contenido, hasta ese alto. `frame(maxHeight:)` lo ocuparía siempre todo.
private struct UpTo: Layout {
  let height: CGFloat
  let least: CGFloat  // aunque falte lugar

  func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout Void) -> CGSize {
    let room = max(least, min(proposal.height ?? height, height))
    // Donde no cabe ni una línea, nada: se vería una tira de letras.
    return subviews[0].sizeThatFits(ProposedViewSize(width: proposal.width, height: room < 16 ? 0 : room))
  }

  func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout Void) {
    subviews[0].place(at: bounds.origin, proposal: ProposedViewSize(bounds.size))
  }
}

/// Letras. El programa no escribe una acción de más de 300. Con una mucho más larga no cabría todo, y lo que se ve es
/// «Qué hacer» y los botones.
private let longAction = 400

/// Por qué algo no anda y qué hacer.
struct AdviceBox: View {
  let advice: Advice

  var body: some View {
    HStack(alignment: .firstTextBaseline, spacing: 8) {
      Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(.orange)
      VStack(alignment: .leading, spacing: 2) {
        Text(verbatim: advice.title).font(.headline)
        (Text(verbatim: advice.reason + " ") + Text("Qué hacer: ").bold() + Text(verbatim: advice.action))
      }
    }
    .textSelection(.enabled)
    .fixedSize(horizontal: false, vertical: true)
    .padding(.horizontal, 14).padding(.vertical, 10)
    .frame(maxWidth: .infinity, alignment: .leading)
    .background(Tone.orange.back.opacity(0.45))
  }
}

private struct DetailText: View {
  let event: GuardEvent
  let story: [(when: String, what: String)]
  let now: Date

  var body: some View {
    let least: CGFloat = (event.action ?? "").count > longAction ? 0 : 26  // una línea y media: antes se corta el título
    VStack(alignment: .leading, spacing: 6) {
      Text(verbatim: event.heading).font(.headline).lineLimit(4).layoutPriority(1)  // el recuadro se achica antes
      Text(verbatim: "\(when(event.shown, now: now)) · \(event.place)" + (source(event).map { " · \($0)" } ?? ""))
        .foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
      if let detail = event.detail, !detail.isEmpty {
        // Uno largo se desplaza dentro de su recuadro, que además se achica si falta lugar: «Qué hacer» siempre se ve.
        UpTo(height: 130, least: least) {
          ViewThatFits(in: .vertical) {
            code(detail)
            ScrollView { code(detail) }
          }
        }
        .background(.quaternary.opacity(0.6), in: RoundedRectangle(cornerRadius: 4))
      }
      if let action = event.action, !action.isEmpty {
        ActionBox(text: action, level: event.level).lineLimit(8).fixedSize(horizontal: false, vertical: true)
      }
      if !story.isEmpty { StoryBox(lines: story, least: least) }
    }
    .textSelection(.enabled)
    .frame(maxWidth: .infinity, alignment: .leading)
  }

  private func code(_ text: String) -> some View {
    Text(verbatim: text).font(.system(size: 11, design: .monospaced)).padding(.horizontal, 6).padding(.vertical, 4)
  }
}

/// Lo que pasó y cuándo. Una historia larga se desplaza dentro de su recuadro, como el detalle.
private struct StoryBox: View {
  let lines: [(when: String, what: String)]
  let least: CGFloat

  var body: some View {
    UpTo(height: 104, least: least) {  // cinco líneas y media: la que queda a la mitad dice que hay más
      ViewThatFits(in: .vertical) {
        text
        ScrollView { text }
      }
    }
  }

  private var text: some View {
    Grid(alignment: .leadingFirstTextBaseline, horizontalSpacing: 14, verticalSpacing: 3) {
      ForEach(lines.indices, id: \.self) { index in
        GridRow {
          Text(verbatim: lines[index].when).monospacedDigit().foregroundStyle(.secondary).fixedSize()
          Text(verbatim: lines[index].what).fixedSize(horizontal: false, vertical: true)
        }
      }
    }
    .frame(maxWidth: .infinity, alignment: .leading)
  }
}

// --- Lo que se puede hacer ---

/// También desde el menú, con la ventana cerrada.
final class LogActions {
  private let monitor: Monitor
  private let front: (Section) -> NSWindow

  /// `front` trae la ventana adelante. Si estaba cerrada, la abre en esa sección.
  init(_ monitor: Monitor, front: @escaping (Section) -> NSWindow) { (self.monitor, self.front) = (monitor, front) }

  func check() { monitor.checkNow(then: showProblem(.check, in: .overview)) }

  func finishInstall() { monitor.finishInstall(then: showProblem(.finishInstall, in: .overview)) }

  /// Busca una versión nueva ahora y dice cómo fue.
  func checkUpdate() {
    monitor.ask(.checkUpdate) { [front] outcome in
      let window = front(.settings)
      if let reason = problem(.checkUpdate, outcome) {
        return ask(Order.checkUpdate.failure, reason, in: window)
      }
      let said = outcome.output.trimmingCharacters(in: .whitespacesAndNewlines)
      let first = said.split(separator: "\n").first.map(String.init) ?? "Listo."
      ask("Buscar actualizaciones", oneLine(first, 300), in: window)
    }
  }

  func review(_ items: [OpenEvent]) {
    monitor.review(items, then: showProblem(.review(key: "", digest: "", state: .open)))
  }

  private func showProblem(_ order: Order, in section: Section = .log) -> (String?) -> Void {
    { [front] reason in
      if let reason { ask(order.failure, reason, in: front(section)) }
    }
  }

  func copy(_ row: LogRow) { copyToClipboard(copyText(row, monitor.open)) }

  func export() {
    let panel = NSSavePanel()
    panel.nameFieldStringValue = "mac-code-guard \(Date().formatted(.iso8601.year().month().day())).jsonl"
    panel.message = "Lleva nombres de archivos y de sitios de esta Mac. Las contraseñas y claves de formas conocidas "
      + "van ocultas, pero puede quedar alguna: míralo antes de mandarlo."
    panel.beginSheetModal(for: front(.log)) { [self] answer in
      guard answer == .OK, let path = panel.url?.path else { return }
      monitor.perform(.export(path), then: showProblem(.export(path)))
    }
  }

  func clear() {
    ask(
      "¿Borrar el registro?", "Se borra la historia y no se puede recuperar. Lo que sigue abierto no se borra, y queda "
        + "una entrada que dice cuándo se borró.", button: "Borrar registro", danger: true, in: front(.log)
    ) { [self] follows in
      if follows { monitor.perform(.clear, then: showProblem(.clear)) }
    }
  }
}
