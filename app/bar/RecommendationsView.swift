// La sección «Recomendaciones»: una tarjeta por cada una.

import SwiftUI

/// El recordatorio de LuLu, que se guarda entre una vez y otra.
final class SavedReminder: ObservableObject {
  @Published private(set) var current: Reminder
  private let save: (Reminder) -> Void

  init(_ current: Reminder, save: @escaping (Reminder) -> Void) { (self.current, self.save) = (current, save) }

  /// Publica y guarda solo lo que cambió: se le pregunta cada pocos segundos.
  @discardableResult func update<Answer>(_ change: (inout Reminder) -> Answer) -> Answer {
    var new = current
    let answer = change(&new)
    if new != current {
      current = new
      save(new)
    }
    return answer
  }
}

struct RecommendationsView: View {
  @ObservedObject var monitor: Monitor
  @ObservedObject var reminder: SavedReminder
  var copy: (String) -> Void = copyToClipboard  // otra en las pruebas

  var body: some View {
    SectionPage {
      SectionTitle(title: "Recomendaciones", text: "Lo que conviene hacer además de tener mac-code-guard.")
    } rows: {
      SwiftUI.Section {
        Card(name: luluAdvice.name) {
          Text(verbatim: luluAdvice.text).fixedSize(horizontal: false, vertical: true)
          if monitor.firewall != .littleSnitch {
            Text("Al configurarlo").fontWeight(.semibold)
            Bullets(texts: luluAdvice.steps)
          }
          HStack(spacing: 16) {
            if monitor.firewall != .littleSnitch {
              PageButton(title: "Abrir la página oficial", spoken: "Abrir la página oficial de LuLu", page: .lulu)
                .buttonStyle(.borderedProminent)
              Spacer(minLength: 0)
            }
            answer
          }
          .padding(.top, 4)
        }
      }
      SwiftUI.Section {
        Card(name: "Cuida tu navegador") {
          BrowsersView(states: monitor.browsers, note: monitor.browsersNote, copy: copy)
          Bullets(texts: browserAdvice)
        }
      }
    }
  }

  /// La casilla o, con uno instalado, que ya lo tiene. Sin un ✓: no se sabe si está encendido.
  @ViewBuilder private var answer: some View {
    if let note = monitor.firewall.note {
      Text(verbatim: note).foregroundStyle(.secondary)
    } else {
      Toggle("No me interesa, no me lo recuerdes", isOn: Binding(
        get: { reminder.current.isOff }, set: { isOff in reminder.update { $0.turn(off: isOff, now: Date()) } }))
        .toggleStyle(.checkbox)
    }
  }
}

private struct Card<Content: View>: View {
  let name: String
  @ViewBuilder let content: Content

  var body: some View {
    VStack(alignment: .leading, spacing: 8) {
      Text(verbatim: name).font(.headline).accessibilityAddTraits(.isHeader)
      content
    }
    .padding(.vertical, 4)
  }
}

private struct Bullets: View {
  let texts: [String]

  var body: some View {
    ForEach(texts, id: \.self) { text in
      HStack(alignment: .firstTextBaseline, spacing: 8) {
        Text(verbatim: "•").accessibilityHidden(true)
        draw(text, .body).fixedSize(horizontal: false, vertical: true)
      }
    }
  }
}
