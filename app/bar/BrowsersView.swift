// Cómo está cada navegador, en la tarjeta «Cuida tu navegador». Lo que dice cada fila se decide en Browsers.swift.

import SwiftUI

struct BrowsersView: View {
  let states: [BrowserState]
  let note: String?
  let copy: (String) -> Void

  var body: some View {
    if !states.isEmpty {
      Text("Así están hoy los navegadores de esta Mac. Se revisan cada 5 minutos.").foregroundStyle(.secondary)
        .fixedSize(horizontal: false, vertical: true)
      VStack(spacing: 0) {
        ForEach(states, id: \.name) { state in
          if state != states.first { Divider() }
          BrowserRow(state: state, copy: copy)
        }
      }
      .overlay { RoundedRectangle(cornerRadius: 8).strokeBorder(Color(nsColor: .separatorColor)) }
      .padding(.vertical, 4)
    }
    if let note { Text(verbatim: note).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true) }
  }
}

/// VoiceOver lee todo junto, y después el botón.
private struct BrowserRow: View {
  let state: BrowserState
  let copy: (String) -> Void

  var body: some View {
    HStack(spacing: 12) {
      VStack(alignment: .leading, spacing: 1) {
        Text(verbatim: state.name)
        ForEach(state.detail, id: \.self) { draw($0, .callout).foregroundStyle(.secondary) }
      }
      .fixedSize(horizontal: false, vertical: true)
      .frame(maxWidth: .infinity, alignment: .leading)
      .readsAs(state.spoken)
      if let page = state.page {
        Button("Copiar dirección") { copy(page) }
          .accessibilityLabel(Text(verbatim: "Copiar la dirección de las extensiones de \(state.name)"))
      }
      HStack(spacing: 4) {
        if let symbol = state.state.symbol { Image(systemName: symbol).imageScale(.small) }
        Text(verbatim: state.state.text)
      }
      .fontWeight(state.state.isPlain ? .regular : .semibold).foregroundStyle(state.state.color)
      .fixedSize().accessibilityHidden(true)
    }
    .padding(.horizontal, 12).padding(.vertical, 8)
  }
}

private extension BrowserState.State {
  var symbol: String? {
    switch self {
    case .good: return "checkmark"
    case .review: return "exclamationmark"
    case .accepted, .unknown, .uncovered: return nil
    }
  }

  /// No pide nada ni promete nada.
  var isPlain: Bool { self == .accepted || self == .uncovered }

  var color: Color {
    switch self {
    case .good: return Tone.green.text
    case .review, .unknown: return Tone.orange.text
    case .accepted, .uncovered: return .secondary
    }
  }
}
