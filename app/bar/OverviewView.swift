// La sección «Estado». Lo que dice lo decide Overview.swift.

import SwiftUI

struct OverviewView: View {
  @ObservedObject var monitor: Monitor
  @ObservedObject var updates: UpdateActions
  let check: () -> Void
  let finish: () -> Void
  let open: (Destination) -> Void
  let showDomains: () -> Void
  let showLists: () -> Void

  var body: some View {
    let report = monitor.report
    SectionPage {
      // Fuera de lo que se desplaza: qué hacer primero siempre se ve.
      VStack(alignment: .leading, spacing: 16) {
        heading(report)
        if let urgent = report.urgent { UrgentBox(urgent: urgent, isFinishing: monitor.isFinishing, finish: finish) }
      }
    } rows: {
      if let version = monitor.newVersion { update(version) }
      if !report.waiting.isEmpty { waiting(report) }
      SwiftUI.Section("Lo que te está cuidando") {
        ForEach(report.rows, id: \.kind) { row in
          StateRowView(row: row.shown) {
            switch row.button {
            case .showDomains:
              Button("Ver la lista", action: showDomains).accessibilityLabel("Ver la lista de dominios")
            case .showLists:
              Button("Ver las listas", action: showLists).accessibilityLabel("Ver las listas de dominios")
            case nil: EmptyView()
            }
          }
        }
      }
    }
  }

  private func heading(_ report: Overview) -> some View {
    HStack(spacing: 18) {
      Image(nsImage: report.state.image("", size: 58)).renderingMode(.template).foregroundStyle(report.state.color)
        .accessibilityHidden(true)  // el título ya lo dice
      VStack(alignment: .leading, spacing: 3) {
        Text(verbatim: report.title).font(.title2.bold()).lineLimit(3).accessibilityAddTraits(.isHeader)
        Text(verbatim: report.note).foregroundStyle(.secondary).lineLimit(2)
      }
      .fixedSize(horizontal: false, vertical: true)
      .frame(maxWidth: .infinity, alignment: .leading)
      checkButton(stands: report.urgent == nil)
    }
  }

  /// Con algo que hacer antes, no compite con ello.
  @ViewBuilder private func checkButton(stands: Bool) -> some View {
    let button = Button(isChecking ? "Revisando…" : "Revisar ahora", action: check).disabled(isChecking)
    if stands { button.buttonStyle(.borderedProminent) } else { button }
  }

  private var isChecking: Bool {
    if case .asked = monitor.check { return true }
    return false
  }

  @ViewBuilder private func update(_ version: String) -> some View {
    SwiftUI.Section("Actualización disponible") {
      HStack(spacing: 12) {
        if updates.isInstalling { ProgressView().controlSize(.small) }
        RowText(
          name: "Hay una versión nueva (\(version))",
          detail: updates.isInstalling ? (updates.installNote ?? "Instalando…")
            : (updates.installProblem ?? "Puedes instalarla desde aquí. macOS te pedirá la contraseña."))
        Button("Qué cambió") {
          if let event = whatChanged(monitor.build, monitor.update) { open(event) } else { show(Page.changelog.url) }
        }
        Button(updates.isInstalling ? "Instalando…" : "Instalar…") { updates.install(version) }
          .disabled(updates.isInstalling)
          .buttonStyle(.borderedProminent)
      }
    }
  }

  private func waiting(_ report: Overview) -> some View {
    let now = Date()
    return SwiftUI.Section("Sin revisar") {
      ForEach(report.first, id: \.key) { item in
        let title = oneLine(item.event.title, 200)
        HStack(spacing: 12) {
          HStack(spacing: 12) {
            Pill(event: item.event, isWaiting: true).frame(width: 62, alignment: .leading)
            VStack(alignment: .leading, spacing: 1) {
              Text(verbatim: title).lineLimit(2)
              Text(verbatim: "\(when(item.event.shown, now: now)) · \(item.event.place)")
                .font(.callout).foregroundStyle(.secondary).lineLimit(1)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
          }
          .accessibilityElement(children: .combine)
          Button("Ver") { open(destination(ofEvent: item.event.id)) }
            .accessibilityLabel(Text(verbatim: "Ver en el registro: \(title)"))
        }
      }
      if let more = report.more { Text(verbatim: more).foregroundStyle(.secondary) }
    }
  }
}

/// Lo primero que hay que hacer. No dice nada de si la vigilancia funciona: eso está en el título y en las filas.
struct UrgentBox: View {
  let urgent: Urgent
  let isFinishing: Bool
  let finish: () -> Void

  var body: some View {
    let tone = urgent.kind == .alert ? Tone.red : .orange
    HStack(spacing: 14) {
      (Text(verbatim: urgent.title).bold() + Text(verbatim: " " + urgent.text))
        .textSelection(.enabled)
        .fixedSize(horizontal: false, vertical: true)
        .frame(maxWidth: .infinity, alignment: .leading)
      if urgent.kind == .permission {
        PageButton(title: "Abrir Ajustes…", spoken: "Abrir Ajustes de Acceso total al disco", page: .privacy)
      }
      if urgent.canFinish {
        if isFinishing { ProgressView().controlSize(.small) }
        Button(isFinishing ? "Terminando…" : "Terminar la instalación", action: finish)
          .disabled(isFinishing)
          .buttonStyle(.borderedProminent)
      }
    }
    .padding(.horizontal, 14).padding(.vertical, 11)
    .background(tone.back, in: RoundedRectangle(cornerRadius: 9))
  }
}
