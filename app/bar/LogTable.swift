// La tabla de «Registro».
//
// Es la de AppKit. La de SwiftUI calcula dónde está una fila que todavía no dibuja, y se equivoca: no llegaba al evento
// que se le pedía, no lo marcaba o marcaba dos. Aquí todas las filas miden lo mismo.

import AppKit
import SwiftUI

struct LogTable: NSViewRepresentable {
  let rows: [LogRow]
  let open: OpenList
  let now: Date
  @ObservedObject var choice: LogChoice

  /// Con los títulos de las columnas y dos filas.
  static let minHeight: CGFloat = 33 + 2 * LogTableSource.rowHeight

  func makeCoordinator() -> LogTableSource { LogTableSource(choice) }
  func makeNSView(context: Context) -> NSScrollView { context.coordinator.scroll }
  func updateNSView(_ scroll: NSScrollView, context: Context) { context.coordinator.show(rows, open, now) }
}

final class LogTableSource: NSObject, NSTableViewDataSource, NSTableViewDelegate {
  static let rowHeight: CGFloat = 44  // dos líneas

  let scroll = LogScroll()
  private let table = LogTableView()
  private let choice: LogChoice
  private var rows: [LogRow] = []
  private var open = OpenList()
  private var now = Date()
  private var isShowing = false  // lo que cambia en la tabla no lo eligió la persona

  private enum Column: String, CaseIterable { case time = "Fecha y hora", kind = "Tipo", what = "Qué pasó" }

  init(_ choice: LogChoice) {
    self.choice = choice
    super.init()
    let widths: [Column: (CGFloat, CGFloat, CGFloat)] = [
      .time: (100, 100, 130), .kind: (118, 118, 118), .what: (100, 415, .greatestFiniteMagnitude),
    ]
    for name in Column.allCases {
      let column = NSTableColumn(identifier: NSUserInterfaceItemIdentifier(name.rawValue))
      column.title = name.rawValue
      (column.minWidth, column.width, column.maxWidth) = widths[name]!
      table.addTableColumn(column)
    }
    table.style = .inset
    table.rowHeight = LogTableSource.rowHeight
    table.gridStyleMask = .solidHorizontalGridLineMask
    table.columnAutoresizingStyle = .uniformColumnAutoresizingStyle  // crecen la fecha, hasta su máximo, y la última
    table.allowsColumnReordering = false
    (table.dataSource, table.delegate) = (self, self)
    scroll.documentView = table
    (scroll.hasVerticalScroller, scroll.autohidesScrollers) = (true, true)
    scroll.source = self
    NotificationCenter.default.addObserver(
      self, selector: #selector(letGo), name: NSScrollView.didLiveScrollNotification, object: scroll)
  }

  func show(_ rows: [LogRow], _ open: OpenList, _ now: Date) {
    keepChosen {
      let isSameList = self.rows.map(\.id) == rows.map(\.id)
      (self.rows, self.open, self.now) = (rows, open, now)
      isShowing = true
      if isSameList {
        // Solo toca las que macOS ya dibujó, que son más que las que se ven.
        table.reloadData(forRowIndexes: IndexSet(rows.indices), columnIndexes: [0, 1, 2])
      } else {
        table.reloadData()
      }
      table.selectRowIndexes(chosen.map { [$0] } ?? [], byExtendingSelection: false)
      isShowing = false
    }
  }

  // --- La fila elegida ---

  /// La que tiene en su historia el evento que se pidió: el de una notificación vieja también la encuentra.
  private var chosen: Int? { choice.event.flatMap { event in rows.firstIndex { $0.has(event) } } }

  /// Si se ve entera, debajo de los títulos de las columnas.
  private var isChosenInView: Bool {
    guard let chosen, chosen < table.numberOfRows else { return false }
    let clip = scroll.contentView, row = table.rect(ofRow: chosen).insetBy(dx: 0, dy: 1)  // macOS redondea los lugares
    return row.minY >= clip.bounds.minY + clip.contentInsets.top && row.maxY <= clip.bounds.maxY
  }

  /// Después de un cambio de la lista o del alto de la tabla, la fila elegida sigue a la vista si ya lo estaba, o si
  /// todavía hay que llegar a ella. Si la persona se desplazó a otra parte, se queda ahí.
  fileprivate func keepChosen(_ change: () -> Void) {
    let isKept = choice.scroll || isChosenInView
    change()
    guard isKept, let chosen, chosen < table.numberOfRows else { return }
    table.scrollRowToVisible(chosen)
    if isChosenInView { choice.scroll = false }  // antes de tener su tamaño no se llega
  }

  /// La persona se desplazó: ya no hay que llegar a ninguna fila.
  @objc fileprivate func letGo() { choice.scroll = false }

  func tableViewSelectionDidChange(_ notification: Notification) {
    guard !isShowing else { return }
    choice.scroll = false
    choice.event = rows.indices.contains(table.selectedRow) ? rows[table.selectedRow].event.id : nil
  }

  // --- Las filas ---

  func numberOfRows(in table: NSTableView) -> Int { rows.count }

  func tableView(_ table: NSTableView, viewFor column: NSTableColumn?, row: Int) -> NSView? {
    guard let column, let name = Column(rawValue: column.identifier.rawValue) else { return nil }
    let cell = table.makeView(withIdentifier: column.identifier, owner: nil) as? LogCell ?? LogCell(column.identifier)
    cell.content = AnyView(content(name, rows[row]))
    return cell
  }

  @ViewBuilder private func content(_ column: Column, _ row: LogRow) -> some View {
    let event = open.visible(row)
    switch column {
    case .time:
      let text = when(event.shown, now: now, inTable: true)
      Text(verbatim: text).monospacedDigit().foregroundStyle(.secondary).lineLimit(text.contains("\n") ? 2 : 1)
    case .kind: Pill(event: event, isWaiting: open.isWaiting(row))
    case .what:
      // Una alerta revisada sigue abierta: no está en rojo, pero se ve.
      let note = event.level != .info && open.entry(for: row)?.reviewed == true ? "Revisada, sigue ahí · " : ""
      VStack(alignment: .leading, spacing: 1) {
        (Text(verbatim: note).foregroundStyle(.secondary) + Text(verbatim: oneLine(event.heading, 300))).lineLimit(1)
        HStack(spacing: 0) {
          Text(verbatim: event.place)
          // Si no cabe todo se corta el lugar, que también está en el detalle.
          if let line = secondLine(row, now: now) { Text(verbatim: " · " + line).layoutPriority(1) }
        }
        .font(.callout).foregroundStyle(.secondary).lineLimit(1)
      }
    }
  }
}

/// Inicio, Fin y las teclas de página también desplazan, y macOS no lo avisa como con el ratón.
private final class LogTableView: NSTableView {
  override func keyDown(with event: NSEvent) {
    (delegate as? LogTableSource)?.letGo()
    super.keyDown(with: event)
  }
}

final class LogScroll: NSScrollView {
  weak var source: LogTableSource?

  override func setFrameSize(_ size: NSSize) {
    guard let source else { return super.setFrameSize(size) }
    source.keepChosen { super.setFrameSize(size) }
  }
}

/// Una celda con una vista de SwiftUI.
private final class LogCell: NSTableCellView {
  private let host = NSHostingView(rootView: AnyView(EmptyView()))
  var content = AnyView(EmptyView()) { didSet { draw() } }
  override var backgroundStyle: NSView.BackgroundStyle { didSet { draw() } }

  init(_ identifier: NSUserInterfaceItemIdentifier) {
    super.init(frame: .zero)
    self.identifier = identifier
    host.sizingOptions = []
    host.autoresizingMask = [.width, .height]
    addSubview(host)
  }

  required init?(coder: NSCoder) { nil }

  /// En la fila elegida, con el color de macOS detrás, los textos se aclaran.
  private func draw() {
    host.rootView = AnyView(
      content.frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
        .environment(\.backgroundProminence, backgroundStyle == .emphasized ? .increased : .standard))
  }
}
