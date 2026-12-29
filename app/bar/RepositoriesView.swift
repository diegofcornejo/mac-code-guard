// La sección «Repositorios»: analizar un repositorio antes de clonarlo. Con el sandbox, un campo para la dirección y los
// análisis anteriores; sin él, cómo descargarlo. Los análisis reales llegan cuando se conecte el motor.

import SwiftUI

/// Descarga Apple container y abre su instalador (7.2 del diseño). Sin el motor conectado, todavía no hace nada.
func downloadSandbox() {
  // TODO: conectar el motor (engine) y descargar Apple container, comprobando firma y huella.
}

/// Busca de nuevo los motores instalados (5.2). Sin el motor conectado, todavía no hace nada.
func findSandbox() {
  // TODO: detectar Colima, Podman, Docker Sandboxes, OrbStack y Docker Desktop.
}

struct RepositoriesView: View {
  let sandbox: SandboxState
  let openSandboxSettings: () -> Void
  let download: () -> Void
  let find: () -> Void

  var body: some View {
    SectionPage {
      HStack(alignment: .top, spacing: 12) {
        SectionTitle(
          title: "Repositorios",
          text: "Analiza un repositorio antes de clonarlo. Nada de él se ejecuta en tu Mac.")
        Spacer(minLength: 0)
        Button("Ajustes del sandbox", action: openSandboxSettings)
      }
    } rows: {
      if sandbox.engine == nil { missingSandbox }
      SwiftUI.Section("Análisis anteriores") {
        Text("Todavía no has analizado ningún repositorio.").foregroundStyle(.secondary)
      }
    }
  }

  private var missingSandbox: some View {
    SwiftUI.Section {
      HStack(spacing: 12) {
        RowText(
          name: "Falta el sandbox",
          detail: "Es una máquina virtual que no ve tus carpetas ni tu red, y se borra al terminar. Apple container es gratis, "
            + "y macOS te pedirá la contraseña para instalarlo.")
        Button("Descargar…", action: download).buttonStyle(.borderedProminent)
      }
      HStack(spacing: 12) {
        RowText(
          name: "¿Ya usas otro?",
          detail: "También sirven Colima y Docker Sandboxes. Con Docker Desktop u OrbStack solo se puede leer el "
            + "repositorio.")
        Button("Buscar otra vez", action: find)
      }
    }
  }
}
