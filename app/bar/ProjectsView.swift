// «Proyectos», una parte de «Protecciones»: en cuáles confió la persona al instalar, y quitarlos. Lo que dice cada fila se
// decide en WatchList.swift.

import SwiftUI

final class ProjectActions: ObservableObject {
  @Published private(set) var isBusy = false
  private let monitor: Monitor
  private let tell: (_ title: String, _ text: String) -> Void

  /// `tell` muestra por qué no se pudo.
  init(_ monitor: Monitor, tell: @escaping (_ title: String, _ text: String) -> Void) {
    (self.monitor, self.tell) = (monitor, tell)
  }

  /// Sin confirmar: lo único que pasa es que npm-guard pregunta otra vez.
  func forget(_ project: TrustedProject) {
    isBusy = true
    monitor.forget(project) { [self] reason in
      rest()
      if let reason { tell(Order.forget(project.path).failure, reason) }
    }
  }

  /// Lee la lista otra vez.
  func load() {
    isBusy = true
    monitor.loadProjects { [self] in rest() }
  }

  /// La lista cambió, y donde se hizo clic puede haber quedado otro proyecto: el segundo clic de un doble clic no lo quita.
  private func rest() {
    DispatchQueue.main.asyncAfter(deadline: .now() + NSEvent.doubleClickInterval) { [self] in isBusy = false }
  }
}

/// Lo que va arriba de la lista.
let projectsIntro = "Confiaste en estos proyectos al instalar. Si en uno aparece algo nuevo que corre código o cambia tus "
  + "protecciones, npm-guard te pregunta otra vez."

struct ProjectsView: View {
  @ObservedObject var monitor: Monitor
  @ObservedObject var actions: ProjectActions

  var body: some View {
    SwiftUI.Section {
      if let projects = monitor.projects {
        if projects.isEmpty { Text("Todavía no has confiado en ningún proyecto.").foregroundStyle(.secondary) }
        // Por su lugar: Swift da por iguales dos nombres con las tildes escritas distinto, y serían la misma fila.
        ForEach(Array(projects.enumerated()), id: \.offset) { row($1) }
      } else if let problem = monitor.projectsProblem {
        HStack(spacing: 12) {
          RowText(name: "La lista no se pudo leer", detail: problem)
          Button("Intentar otra vez") { actions.load() }
        }
      } else {
        ProgressView().controlSize(.small).frame(maxWidth: .infinity)
      }
    } footer: {
      Text("Si quitas uno, npm-guard te pregunta la próxima vez que instales ahí. No borra nada del proyecto. Para sumar "
        + "uno, instala en él desde tu Terminal: así ves primero lo que trae.")
        .foregroundStyle(.secondary).multilineTextAlignment(.leading).fixedSize(horizontal: false, vertical: true)
        .frame(maxWidth: .infinity, alignment: .leading)
    }
    .disabled(actions.isBusy)
  }

  private func row(_ project: TrustedProject) -> some View {
    let name = project.name, place = project.place(home: monitor.place.home), detail = project.detail(now: Date())
    return HStack(spacing: 12) {
      VStack(alignment: .leading, spacing: 1) {
        cut(name)
        HStack(spacing: 0) {
          cut(place).font(.system(.callout, design: .monospaced))
          Text(verbatim: " · " + detail).font(.callout).fixedSize()
        }
        .foregroundStyle(.secondary)
      }
      .frame(maxWidth: .infinity, alignment: .leading)
      .readsAs("\(name), \(place), \(detail)")
      Button("Quitar") { actions.forget(project) }.accessibilityLabel(Text(verbatim: "Quitar \(name)"))
    }
  }

  /// En una línea. Si no cabe, lleva … en el medio, y se ve entero al dejar el ratón encima.
  private func cut(_ text: String) -> some View {
    Text(verbatim: text).lineLimit(1).truncationMode(.middle).help(Text(verbatim: text))
  }
}
