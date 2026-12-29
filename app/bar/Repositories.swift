// La sección «Repositorios»: el estado del sandbox y lo que se sabe de cada análisis. Solo Foundation, para probarlo
// sin pantalla. Lo que viene de un archivo o de la Terminal se trata como dato ajeno: con límites y sin evaluarlo.

import Foundation

/// Los motores del sandbox, en el orden en que se intentan (sección 5.2 del diseño). Apple container primero;
/// luego Colima, los de Docker y OrbStack. Podman queda para después.
enum SandboxEngine: String, CaseIterable {
  case appleContainer, colima, dockerSandboxes, dockerDesktop, orbStack, podman

  var name: String {
    switch self {
    case .appleContainer: return "Apple container"
    case .colima: return "Colima"
    case .dockerSandboxes: return "Docker Sandboxes"
    case .podman: return "Podman"
    case .orbStack: return "OrbStack"
    case .dockerDesktop: return "Docker Desktop"
    }
  }

  /// Si instala las dependencias dentro de la máquina, o solo lee el repositorio (5.2).
  var installs: Bool {
    switch self {
    case .orbStack, .dockerDesktop: return false
    default: return true
    }
  }
}

/// Lo que se sabe del sandbox. Sin motor, `engine` es nil y las opciones quedan apagadas.
struct SandboxState: Equatable {
  var engine: SandboxEngine?

  /// Si el motor elegido instala las dependencias, o solo lee.
  var installs: Bool { engine?.installs ?? false }

  static let none = SandboxState(engine: nil)
}

/// La conclusión de un análisis, como `findings.py` la calcula: «no», «review» o «nothing».
enum RepoConclusion: String, Equatable {
  case nothing, review, no

  /// Lo que dice arriba del informe, con el color que le toca (CODES en findings.py).
  var title: String {
    switch self {
    case .nothing: return "No se encontró nada sospechoso"
    case .review: return "Revisa antes"
    case .no: return "No lo clones"
    }
  }

  var level: Level {
    switch self {
    case .nothing: return .limpio
    case .review: return .aviso
    case .no: return .alerta
    }
  }
}

/// Un hallazgo del informe. `where` es el archivo y línea, o «Instalación» para lo que pasó al instalar.
struct RepoFinding: Equatable {
  var level: Level
  var place: String  // el archivo, o «Instalación»
  var title: String
  var detail: String
}

/// Lo que queda de un análisis, como se guarda en «Repositorios»: sin el código, solo hallazgos y fragmentos (7.1).
struct RepoReport: Equatable {
  var address: String
  var branch: String
  var commit: String
  var conclusion: RepoConclusion
  var findings: [RepoFinding]
  var phases: [Bool]  // descarga, lectura, paquetes e instalación, en ese orden
  var installed: Bool
  var missing: [String]
  var checked: Date?

  var shown: String { address }
}
