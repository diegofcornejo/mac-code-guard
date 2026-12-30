// La sección «Protecciones»: qué se revisa, las listas, y agregar o quitar lo propio.

import AppKit
import SwiftUI

struct WatchView: View {
  @ObservedObject var monitor: Monitor
  @ObservedObject var choice: WindowChoice
  @ObservedObject var actions: WatchActions
  let projects: ProjectActions

  var body: some View {
    SectionPage {
      VStack(alignment: .leading, spacing: 14) {
        SectionTitle(
          title: "Protecciones", text: "Lo que viene del repositorio no se puede quitar. Puedes sumar lo tuyo.")
        Picker("Partes de «Protecciones»", selection: $choice.part) {
          ForEach(WatchPart.allCases, id: \.self) { Text(verbatim: $0.name).tag($0) }
        }
        .pickerStyle(.segmented).labelsHidden().fixedSize()
        if choice.part == .projects { Text(verbatim: projectsIntro).fixedSize(horizontal: false, vertical: true) }
      }
    } rows: {
      switch choice.part {
      case .areas: areas
      case .domains: entries("Agregar dominio…", .domain, monitor.list?.domains)
      case .files: entries("Agregar archivo…", .file, monitor.list?.files)
      case .projects: ProjectsView(monitor: monitor, actions: projects)
      case .lists: EmptyView()  // todavía no tiene página: la pestaña existe y no muestra nada
      }
    }
  }

  // --- Qué revisa ---

  private var areas: some View {
    ForEach(watchedAreas, id: \.name) { area in
      if area == tracesArea {
        DisclosureGroup(isExpanded: $choice.showsTraces) { traces } label: { line(area) }
      } else {
        line(area)
      }
    }
  }

  private func line(_ area: WatchedArea) -> some View {
    HStack(spacing: 12) {
      RowText(name: area.name, detail: area.detail)
      Text(verbatim: area.frequency).foregroundStyle(.secondary).fixedSize()
    }
    .accessibilityElement(children: .combine)
  }

  @ViewBuilder private var traces: some View {
    if let list = monitor.list {
      VStack(alignment: .leading, spacing: 5) {
        ForEach(Array(list.traces.enumerated()), id: \.offset) { path($1) }
        Text(verbatim: otherTraces).font(.callout).foregroundStyle(.secondary).padding(.top, 5)
          .fixedSize(horizontal: false, vertical: true)
      }
      .padding(.leading, 12).padding(.top, 6)
    } else {
      notRead
    }
  }

  // --- Dominios y archivos ---

  private func entries(_ button: String, _ kind: ListChange.Kind, _ entries: [WatchEntry]?) -> some View {
    Group {
      if let error = monitor.list?.error {
        SwiftUI.Section {
          Label {
            VStack(alignment: .leading, spacing: 4) {
              Text("Falta lo tuyo").bold()
              Text(verbatim: error).textSelection(.enabled)
            }
          } icon: { Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(.orange) }
        }
      }
      SwiftUI.Section {
        if let entries {
          // Por su lugar: Swift da por iguales dos nombres con las tildes escritas distinto, y serían la misma fila.
          ForEach(Array(entries.enumerated()), id: \.offset) { row($1, kind) }
        } else {
          notRead
        }
      } footer: {
        VStack(alignment: .leading, spacing: 12) {
          Button(button) { actions.add(kind) }.disabled(!canChange)
          Text("macOS puede pedirte la contraseña cuando agregas o quitas algo aquí. Si el cuadro sale sin que pulses un "
            + "botón, no es de mac-code-guard: no la escribas.")
            .foregroundStyle(.secondary)
        }
        .multilineTextAlignment(.leading)
        .fixedSize(horizontal: false, vertical: true)
        .frame(maxWidth: .infinity, alignment: .leading)
      }
    }
    .disabled(actions.isBusy)
  }

  private var canChange: Bool { monitor.list?.canChange == true }

  private func row(_ entry: WatchEntry, _ kind: ListChange.Kind) -> some View {
    HStack(spacing: 12) {
      let origin = entry.own ? "tuyo" : "del repositorio"
      path(entry.value).accessibilityLabel(Text(verbatim: "\(visible(entry.value)), \(origin)"))
      Text(verbatim: origin).foregroundStyle(entry.own ? Tone.blue.text : .secondary).accessibilityHidden(true)
      if entry.own {
        Button("Quitar") { actions.validate(ListChange(action: .remove, kind: kind, value: entry.value)) }
          .disabled(!canChange).accessibilityLabel(Text(verbatim: "Quitar \(visible(entry.value))"))
      }
    }
  }

  private func path(_ value: String) -> some View {
    Text(verbatim: visible(value)).font(.system(.body, design: .monospaced)).lineLimit(1).truncationMode(.middle)
      .textSelection(.enabled).help(Text(verbatim: visible(value)))
      .frame(maxWidth: .infinity, alignment: .leading)
  }

  @ViewBuilder private var notRead: some View {
    if let problem = monitor.listProblem {
      HStack(spacing: 12) {
        RowText(name: "No se pudo leer la lista", detail: problem)
        Button("Intentar otra vez") { monitor.loadList() }
      }
    } else {
      ProgressView().controlSize(.small).frame(maxWidth: .infinity)
    }
  }
}

// --- Agregar y quitar ---

final class WatchActions: ObservableObject {
  @Published private(set) var isBusy = false
  private let monitor: Monitor
  private let front: () -> NSWindow

  /// `front` trae la ventana adelante. Si estaba cerrada, la abre en «Protecciones».
  init(_ monitor: Monitor, front: @escaping () -> NSWindow) { (self.monitor, self.front) = (monitor, front) }

  /// Lo que responde un programa. La persona pudo cerrar la ventana mientras tanto.
  private func answer(_ title: String, _ text: String, button: String? = nil, then: @escaping () -> Void = {}) {
    ask(title, text, button: button, in: front()) { if $0 { then() } }
  }

  func add(_ kind: ListChange.Kind) {
    let window = front()
    if kind == .domain {
      let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 260, height: 24))
      field.placeholderString = "sitio-raro.com"
      ask(
        "¿Qué dominio quieres bloquear?", "Escríbelo como sale en el navegador.", button: "Seguir", field: field,
        in: window
      ) { [self] follows in
        if follows { validate(ListChange(action: .add, kind: kind, value: field.stringValue)) }
      }
      return
    }
    let panel = NSOpenPanel()
    panel.directoryURL = URL(fileURLWithPath: monitor.place.home)
    panel.showsHiddenFiles = true
    panel.resolvesAliases = false  // si es un enlace, se vigila el enlace que eligió
    panel.message = "Elige un archivo de inicio de tu carpeta personal, por ejemplo uno que cargue tu .zshrc."
    panel.prompt = "Elegir"
    panel.beginSheetModal(for: window) { [self] answer in
      guard answer == .OK, let path = panel.url?.path else { return }
      validate(ListChange(action: .add, kind: kind, value: fromHome(path, home: monitor.place.home)))
    }
  }

  /// Antes de pedir la contraseña comprueba que se pueda hacer, y dice qué va a pasar.
  func validate(_ change: ListChange) {
    isBusy = true
    monitor.ask(.validate(change)) { [self] outcome in
      isBusy = false
      if let reason = problem(.validate(change), outcome) {
        return answer(Order.validate(change).failure, reason)
      }
      var ready = change
      ready.value = outcome.output.trimmingCharacters(in: .newlines)  // como se guarda
      answer(ready.question.title, ready.question.text, button: "Seguir") { [self] in apply(ready) }
    }
  }

  private func apply(_ change: ListChange) {
    isBusy = true
    monitor.change(.ownList, change.words) { [self] result in
      isBusy = false
      if case .failed(let reason) = result { answer("No se cambió nada", reason) }
      monitor.loadList()
    }
  }
}
