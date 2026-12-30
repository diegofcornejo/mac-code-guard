// «Listas», una parte de «Protecciones»: las cinco listas de dominios, actualizarlas con permiso de macOS, buscar un
// dominio y editar los scripts de instalación permitidos. Lo que decide cada fila está en WatchList.swift.

import SwiftUI

struct ListsView: View {
  @ObservedObject var monitor: Monitor
  @ObservedObject var actions: ListsActions

  @ViewBuilder var body: some View {
    switch listsPage(info: monitor.lists, problem: monitor.listsProblem) {
    case .loading:
      SwiftUI.Section { ProgressView().controlSize(.small).frame(maxWidth: .infinity) }
    case .failed(let problem):
      SwiftUI.Section {
        HStack(spacing: 12) {
          RowText(name: "No se pudieron leer las listas", detail: problem)
          Button("Intentar otra vez") { monitor.loadLists() }
        }
      }
    case .ready(let info, let warning):
      if let warning { warningSection(warning) }
      header(info)
      unreadable(info)
      table(info)
      domainSearch(info)
      allowed(info)
    }
  }

  /// Lo que se muestra arriba de las listas que ya estaban cuando la última lectura falló, para que no parezcan de ahora.
  private func warningSection(_ problem: String) -> some View {
    SwiftUI.Section {
      HStack(spacing: 12) {
        RowText(name: "No se pudieron leer las listas otra vez", detail: problem)
        Button("Intentar otra vez") { monitor.loadLists() }
      }
    }
  }

  // --- Arriba: última actualización, última búsqueda y actualizar todas ---

  private func header(_ info: ListsInfo) -> some View {
    let now = Date()
    let detail = [listsCheckedText(info.checked, now: now), listsAvailableText(info.available)]
      .compactMap { $0 }.joined(separator: " ")
    return SwiftUI.Section {
      HStack(spacing: 12) {
        RowText(name: listsUpdatedText(info.updated, now: now), detail: detail)
        Button(actions.isUpdating ? "Actualizando…" : "Actualizar ahora") { actions.update() }
          .disabled(actions.isUpdating)
      }
      if let progress = actions.progress {
        HStack(spacing: 12) {
          ProgressView().controlSize(.small)
          Text(verbatim: progress).foregroundStyle(.secondary)
        }
      }
      if let note = actions.note {
        Text(verbatim: note).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
      }
      if let problem = actions.problem {
        Label {
          Text(verbatim: problem).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
        } icon: {
          Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(.orange)
        }
      }
    }
  }

  @ViewBuilder private func unreadable(_ info: ListsInfo) -> some View {
    let names = unreadableLists(info)
    if !names.isEmpty {
      SwiftUI.Section {
        RowText(name: "No se pudieron leer todas las listas", detail: unreadableListsText(names))
      }
    }
  }

  // --- Las cinco listas ---

  private func table(_ info: ListsInfo) -> some View {
    let rows = listsRows(info, isUpdating: actions.isUpdating, now: Date())
    return SwiftUI.Section {
      ForEach(Array(rows.enumerated()), id: \.offset) { item in listRow(item.element) }
    } header: {
      Text("Listas de dominios")
    } footer: {
      Text("Actualizar una lista pide la contraseña de macOS. Si no hay cambios, no la pide.")
        .foregroundStyle(.secondary).multilineTextAlignment(.leading).fixedSize(horizontal: false, vertical: true)
        .frame(maxWidth: .infinity, alignment: .leading)
    }
  }

  private func listRow(_ row: ListsRow) -> some View {
    HStack(spacing: 12) {
      VStack(alignment: .leading, spacing: 1) {
        HStack(spacing: 6) {
          Text(verbatim: row.label)
          Text(verbatim: row.name).font(.system(.callout, design: .monospaced)).foregroundStyle(.secondary)
          if row.isNew {
            Text(verbatim: "Hay una nueva")
              .font(.system(size: 11, weight: .semibold)).foregroundStyle(Tone.blue.text)
              .padding(.horizontal, 6).padding(.vertical, 1).background(Tone.blue.back, in: Capsule())
          }
        }
        Text(verbatim: row.detail).font(.callout).foregroundStyle(.secondary)
          .fixedSize(horizontal: false, vertical: true)
        Text(verbatim: listRowDetail(row)).font(.callout).foregroundStyle(.secondary)
          .fixedSize(horizontal: false, vertical: true)
      }
      .frame(maxWidth: .infinity, alignment: .leading)
      .readsAs("\(row.label), \(row.name), \(row.detail), \(listRowDetail(row))")
      Button("Actualizar") { actions.update(row.name) }
        .disabled(!row.canUpdate)
        .accessibilityLabel(Text(verbatim: "Actualizar \(row.label)"))
    }
  }

  // --- Buscar un dominio ---

  private func domainSearch(_ info: ListsInfo) -> some View {
    let words = actions.query.trimmingCharacters(in: .whitespacesAndNewlines)
    let rows = actions.found.map { searchMatches($0, lists: info.lists) } ?? []
    return SwiftUI.Section {
      HStack(spacing: 12) {
        TextField("ejemplo.com", text: $actions.query)
          .onSubmit { actions.find(actions.query) }
          .accessibilityLabel("Buscar un dominio en las listas")
        Button(actions.isSearching ? "Buscando…" : "Buscar") { actions.find(actions.query) }
          .disabled(actions.isSearching || words.isEmpty)
      }
      if let problem = actions.searchProblem {
        RowText(name: "No se pudo buscar en las listas", detail: problem)
      }
      if let found = actions.found {
        if let note = searchNote(found, matches: rows) {
          Text(verbatim: note).foregroundStyle(.secondary)
        } else {
          ForEach(Array(rows.enumerated()), id: \.offset) { item in searchRow(item.element) }
        }
      }
    } header: {
      Text("Buscar un dominio")
    } footer: {
      Text("Busca en las cinco listas que valen en esta Mac. No sale a internet.")
        .foregroundStyle(.secondary).multilineTextAlignment(.leading).fixedSize(horizontal: false, vertical: true)
        .frame(maxWidth: .infinity, alignment: .leading)
    }
  }

  private func searchRow(_ row: ListsSearchRow) -> some View {
    VStack(alignment: .leading, spacing: 1) {
      HStack(spacing: 6) {
        Text(verbatim: row.entry).font(.system(.body, design: .monospaced)).lineLimit(1).truncationMode(.middle)
        Text(verbatim: "en \(row.label)").foregroundStyle(.secondary).lineLimit(1)
      }
      .frame(maxWidth: .infinity, alignment: .leading)
      Text(verbatim: row.kind + (row.rdap.map { ": \($0)" } ?? "")).font(.callout).foregroundStyle(.secondary)
        .fixedSize(horizontal: false, vertical: true)
    }
    .readsAs([row.entry, "en \(row.label)", row.kind, row.rdap].compactMap { $0 }.joined(separator: ", "))
  }

  // --- Scripts de instalación permitidos ---

  private func allowed(_ info: ListsInfo) -> some View {
    let matches = allowedMatches(info.allowed, query: actions.scriptQuery)
    let trimmed = actions.newScript.trimmingCharacters(in: .whitespacesAndNewlines)
    return SwiftUI.Section {
      if let error = info.allowedError {
        RowText(name: "No se pudo leer la lista de scripts permitidos", detail: error)
      } else {
        TextField("Buscar permiso…", text: $actions.scriptQuery)
          .accessibilityLabel("Buscar un permiso")
        if info.allowed.isEmpty {
          Text("Todavía no hay ningún paquete con permiso para ejecutar scripts de instalación.")
            .foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        } else if matches.isEmpty {
          Text(verbatim: "Ningún permiso coincide con «\(actions.scriptQuery)».").foregroundStyle(.secondary)
        } else {
          ForEach(Array(matches.enumerated()), id: \.offset) { item in allowedRow(item.element) }
        }
      }
      if let problem = actions.allowedProblem {
        RowText(name: "No se cambió la lista de scripts permitidos", detail: problem)
      }
    } header: {
      Text("Scripts de instalación permitidos")
    } footer: {
      VStack(alignment: .leading, spacing: 12) {
        HStack(spacing: 12) {
          TextField("Paquete, por ejemplo sharp o sharp@1.2.3", text: $actions.newScript)
            .onSubmit { actions.addTyped() }
            .accessibilityLabel("Paquete que puede ejecutar scripts de instalación")
          Button("Agregar") { actions.addTyped() }.disabled(actions.isBusy || trimmed.isEmpty)
        }
        Text("Vale para npm y para yarn 1 en una Terminal con npm-guard. Se guarda en tu ~/.npmrc y no pide contraseña.")
          .foregroundStyle(.secondary).multilineTextAlignment(.leading).fixedSize(horizontal: false, vertical: true)
          .frame(maxWidth: .infinity, alignment: .leading)
      }
    }
    .disabled(actions.isBusy)
  }

  private func allowedRow(_ name: String) -> some View {
    HStack(spacing: 12) {
      Text(verbatim: name).font(.system(.body, design: .monospaced)).lineLimit(1).truncationMode(.middle)
        .textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading)
      Button("Quitar") { actions.removeAllowed(name) }
        .disabled(actions.isBusy)
        .accessibilityLabel(Text(verbatim: "Quitar \(name)"))
    }
  }
}
