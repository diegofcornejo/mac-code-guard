// Los colores y las piezas que usan varias secciones de la ventana, y la ventana de una alerta.

import AppKit
import SwiftUI

// --- Colores ---

extension Color {
  /// Los de la maqueta y sus parejas para el modo oscuro.
  init(_ light: Int, dark: Int) {
    self.init(nsColor: NSColor(name: nil) { appearance in
      let hex = appearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua ? dark : light
      func part(_ shift: Int) -> CGFloat { CGFloat(hex >> shift & 0xff) / 255 }
      return NSColor(srgbRed: part(16), green: part(8), blue: part(0), alpha: 1)
    })
  }
}

struct Tone {
  let back: Color, text: Color, line: Color

  static let red = Tone(back: Color(0xffe5e3, dark: 0x4f1713), text: Color(0xc4170c, dark: 0xff9b93), line: .red)
  static let orange = Tone(back: Color(0xfff1db, dark: 0x4a2f07), text: Color(0xa45d00, dark: 0xffc069), line: .orange)
  static let yellow = Tone(back: Color(0xfff8d6, dark: 0x423803), text: Color(0x8a6d00, dark: 0xf2d85c), line: .yellow)
  static let blue = Tone(back: Color(0xe3f0ff, dark: 0x0d2f57), text: Color(0x0058b0, dark: 0x8fc4ff), line: .blue)
  static let green = Tone(back: Color(0xe4f7e9, dark: 0x12391d), text: Color(0x1e7a35, dark: 0x83dd9b), line: .green)
  static let gray = Tone(back: Color(0xececee, dark: 0x3a3a3c), text: Color(0x55555a, dark: 0xc7c7cc), line: .gray)

  static func of(_ level: Level) -> Tone {
    switch level {
    case .alerta: return red
    case .aviso: return orange
    case .cambio: return yellow
    case .actualizacion: return blue
    case .limpio: return green
    case .info: return gray
    }
  }
}

extension IconState {
  var color: Color {
    switch self {
    case .ok: return .primary
    case .alert: return .red
    case .change: return .yellow
    case .setup, .stale: return .orange
    }
  }
}

/// La app de prueba lo dice en cada ventana.
func windowTitle(_ title: String) -> String { testRoot.isEmpty ? title : title + " (prueba)" }

// --- Piezas ---

/// Una sección hecha de grupos de filas. Lo de arriba no se mueve al desplazarse, y queda alineado con los grupos
/// aunque la ventana sea ancha: sin estos márgenes, macOS centra solo los grupos.
struct SectionPage<Top: View, Rows: View>: View {
  @ViewBuilder let top: Top
  @ViewBuilder let rows: Rows

  var body: some View {
    GeometryReader { space in
      let side = max(0, (space.size.width - 720) / 2)
      VStack(spacing: 0) {
        top.frame(maxWidth: .infinity, alignment: .leading).padding(.horizontal, side + 20).padding(.top, 6)
        Form { rows }.formStyle(.grouped).contentMargins(.horizontal, side, for: .scrollContent)
      }
    }
  }
}

struct SectionTitle: View {
  let title: String
  let text: String

  var body: some View {
    VStack(alignment: .leading, spacing: 3) {
      Text(verbatim: title).font(.title2.bold()).accessibilityAddTraits(.isHeader)
      Text(verbatim: text).foregroundStyle(.secondary)
    }
    .fixedSize(horizontal: false, vertical: true)
  }
}

/// Lo que va entre `, con la letra de la Terminal. Un signo que no se ve, después de //, no deja partir una dirección.
func draw(_ text: String, _ font: Font) -> Text {
  text.components(separatedBy: "`").enumerated().reduce(Text(verbatim: "")) { all, part in
    let isCode = part.offset % 2 == 1
    let shown = isCode ? part.element.replacingOccurrences(of: "//", with: "//\u{2060}") : part.element
    return all + Text(verbatim: shown).font(isCode ? font.monospaced() : font)
  }
}

/// Un nombre y, debajo, qué quiere decir.
struct RowText: View {
  let name: String
  let detail: String

  var body: some View {
    VStack(alignment: .leading, spacing: 1) {
      Text(verbatim: name)
      Text(verbatim: detail).font(.callout).foregroundStyle(.secondary)
    }
    .fixedSize(horizontal: false, vertical: true)
    .frame(maxWidth: .infinity, alignment: .leading)
    .accessibilityElement(children: .combine)
  }
}

/// Una fila con su estado, y con un botón antes si lo tiene. VoiceOver lee todo junto, y después el botón.
struct StateRowView<Extra: View>: View {
  let row: StateRow
  @ViewBuilder var extra: Extra

  var body: some View {
    HStack(spacing: 12) {
      RowText(name: row.name, detail: row.detail).readsAs(row.spoken)
      extra
      HStack(spacing: 4) {
        Image(systemName: row.state.symbol).imageScale(.small)
        Text(verbatim: row.word)
      }
      .fontWeight(.semibold).foregroundStyle(row.state.color).fixedSize().accessibilityHidden(true)
    }
  }
}

extension View {
  /// VoiceOver lee `text` en lugar de cada parte.
  func readsAs(_ text: String) -> some View {
    accessibilityElement(children: .ignore).accessibilityLabel(Text(verbatim: text))
      .accessibilityAddTraits(.isStaticText)
  }
}

extension Protection {
  var color: Color {
    switch self {
    case .good: return Tone.green.text
    case .missing, .stopped, .behind: return Tone.orange.text
    case .unknown: return .secondary
    }
  }
}

/// La ventana donde preguntar, sin abrir un cuadro modal que detenga todo.
func appWindow() -> NSWindow? { NSApp.keyWindow ?? NSApp.mainWindow ?? NSApp.windows.first }

func copyToClipboard(_ text: String) {
  NSPasteboard.general.clearContents()
  NSPasteboard.general.setString(text, forType: .string)
}

/// El tipo de un evento. Una alerta, un aviso o un cambio tiene su color mientras falte revisarlo.
struct Pill: View {
  let event: GuardEvent
  let isWaiting: Bool

  var body: some View {
    let tone = isWaiting || event.level.rank == 3 ? Tone.of(event.level) : .gray
    Text(verbatim: event.label).font(.system(size: 10.5, weight: .bold)).foregroundStyle(tone.text).fixedSize()
      .padding(.horizontal, 7).padding(.vertical, 1.5).background(tone.back, in: Capsule())
  }
}

struct Message: View {
  let title: String
  let text: String

  var body: some View {
    VStack(spacing: 4) {
      Text(verbatim: title).font(.headline)
      Text(verbatim: text).foregroundStyle(.secondary)
    }.multilineTextAlignment(.center).padding()
  }
}

/// «Qué hacer», con una raya al lado del color del evento.
struct ActionBox: View {
  let text: String
  let level: Level

  var body: some View {
    let tone = Tone.of(level), (title, rest) = actionParts(text)
    (Text(verbatim: title + " ").bold() + Text(verbatim: rest))
      .padding(.horizontal, 10).padding(.vertical, 6)
      .frame(maxWidth: .infinity, alignment: .leading)
      .background(tone.back.opacity(0.45))
      .overlay(alignment: .leading) { Rectangle().fill(tone.line).frame(width: 3) }
      .clipShape(RoundedRectangle(cornerRadius: 4))
  }
}
