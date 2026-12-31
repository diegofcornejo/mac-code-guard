// La sección «Información»: licencia y proyectos que usa mac-code-guard.

import SwiftUI

struct InformationView: View {
  var body: some View {
    SectionPage {
      SectionTitle(
        title: "Información",
        text: "Créditos, licencia y los proyectos que usa mac-code-guard.")
    } rows: {
      SwiftUI.Section("Licencia") {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
          RowText(name: creditsLicense, detail: creditsLicenseDetail)
          PageButton(title: "Ver licencia", spoken: "Abrir la licencia MIT en GitHub", page: .license)
        }
      }
      SwiftUI.Section("Proyectos usados") {
        ForEach(Array(creditsProjects.enumerated()), id: \.offset) { _, project in
          HStack(alignment: .firstTextBaseline, spacing: 12) {
            VStack(alignment: .leading, spacing: 2) {
              Text(verbatim: project.name).font(.callout)
              Text(verbatim: project.detail).font(.caption).foregroundStyle(.secondary)
              Text(verbatim: project.page.url.absoluteString).font(.caption.monospaced())
                .foregroundStyle(.secondary).textSelection(.enabled)
            }
            Spacer(minLength: 4)
            PageButton(title: "Abrir", spoken: "Abrir \(project.name)", page: project.page)
          }
        }
      }
    }
  }
}
