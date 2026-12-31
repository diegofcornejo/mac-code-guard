// Las secciones de la ventana: a cuál va cada clic, y lo que dicen «Protecciones» y «Ajustes». Lo que dice «Estado» se
// decide en Overview.swift, y lo de «Recomendaciones», en Recommendations.swift y en Browsers.swift. Tampoco usa la pantalla.

import Combine
import Foundation

enum Section: CaseIterable {
  case overview, log, watch, repositories, recommendations, settings, information

  var name: String {
    switch self {
    case .overview: return "Estado"
    case .log: return "Registro"
    case .watch: return "Protecciones"
    case .repositories: return "Repositorios"
    case .recommendations: return "Recomendaciones"
    case .settings: return "Ajustes"
    case .information: return "Información"
    }
  }

  /// El símbolo de macOS que va en la lista. Sin un ✓: ahí no se sabe cómo está nada.
  var symbol: String {
    switch self {
    case .overview: return "shield"
    case .log: return "list.bullet"
    case .watch: return "eye"
    case .repositories: return "shippingbox"
    case .recommendations: return "star"
    case .settings: return "slider.horizontal.3"
    case .information: return "info.circle"
    }
  }
}

/// Lo que va a la derecha de una sección, en la lista.
struct SectionMark: Equatable {
  var text: String
  var level: Level  // el que le da el color
  var spoken: String
}

/// En «Registro», cuántos hay sin revisar, con el color del más grave. En «Recomendaciones», cuántas recomendaciones
/// quedan por resolver; sin ninguna y con algo de un navegador sin revisar, el «!» de siempre. Ninguno de los dos cambia
/// el ícono ni el estado de la app.
func mark(of section: Section, _ open: OpenList, _ browsers: [BrowserState], pending: Int) -> SectionMark? {
  switch section {
  case .log:
    let count = open.waiting.count
    return open.waiting.first.map { SectionMark(text: "\(count)", level: $0.event.level, spoken: "\(count) sin revisar") }
  case .recommendations:
    if pending > 0 {
      return SectionMark(
        text: "\(pending)", level: .aviso,
        spoken: pending == 1 ? "1 recomendación pendiente" : "\(pending) recomendaciones pendientes")
    }
    return hasBrowserWaiting(browsers, open) ? SectionMark(text: "!", level: .aviso, spoken: "hay algo por revisar") : nil
  case .overview, .watch, .repositories, .settings, .information: return nil
  }
}

/// Las partes de «Protecciones».
enum WatchPart: CaseIterable {
  case areas, domains, files, projects, lists

  var name: String {
    switch self {
    case .areas: return "Qué revisa"
    case .domains: return "Dominios"
    case .files: return "Archivos de inicio"
    case .projects: return "Proyectos"
    case .lists: return "Listas"
    }
  }
}

/// Licencia del proyecto y los proyectos abiertos que usa la aplicación.
let creditsLicense = "Licencia MIT"
let creditsLicenseDetail = "mac-code-guard está bajo la licencia MIT. Copyright © 2026 Diego Cornejo. El texto completo está en el archivo LICENSE del repositorio."
struct CreditProject: Equatable {
  var name: String
  var detail: String
  var page: Page
}
let creditsProjects: [CreditProject] = [
  CreditProject(name: "Apple container", detail: "Motor del sandbox: crea y borra la máquina desechable.", page: .appleContainer),
  CreditProject(name: "Colima", detail: "Motor alternativo para el sandbox.", page: .colima),
  CreditProject(name: "osv-scanner", detail: "Consulta de vulnerabilidades y malware conocidos.", page: .osvScanner),
  CreditProject(name: "OSV", detail: "Base pública de vulnerabilidades y malware.", page: .osv),
  CreditProject(name: "Debian", detail: "Imagen base del sandbox.", page: .debian),
  CreditProject(name: "Node.js", detail: "Entorno de JavaScript dentro del sandbox.", page: .node),
  CreditProject(name: "npm", detail: "Gestor de paquetes de JavaScript.", page: .npm),
  CreditProject(name: "pnpm", detail: "Gestor de paquetes de JavaScript.", page: .pnpm),
  CreditProject(name: "Yarn", detail: "Gestor de paquetes de JavaScript.", page: .yarn),
  CreditProject(name: "Bun", detail: "Gestor de paquetes y entorno de JavaScript.", page: .bun),
  CreditProject(name: "Python", detail: "Lector y programas del guard, también dentro del sandbox.", page: .python),
  CreditProject(name: "Git", detail: "Descarga del repositorio y control de versiones.", page: .git),
  CreditProject(name: "HaGeZi DNS Blocklists", detail: "Lista pública de dominios peligrosos.", page: .hagezi),
  CreditProject(name: "Swift, SwiftUI y AppKit", detail: "La ventana y la app de la barra de menú.", page: .swift),
]

/// Las partes de «Ajustes», cuando el sandbox está disponible.
enum SettingsPart: CaseIterable {
  case general, sandbox

  var name: String {
    switch self {
    case .general: return "General"
    case .sandbox: return "Sandbox"
    }
  }
}

// --- A dónde va cada clic ---

struct Destination: Equatable {
  var section: Section
  var event: String?  // el que se elige en «Registro». nil: el más importante
  var showsUninstall = false  // en «Ajustes», baja hasta «Desinstalar»
}

/// nil si esa línea del menú no abre la ventana.
func destination(of action: MenuAction) -> Destination? {
  switch action {
  case .open(let section): return Destination(section: section)
  case .showEvent(let event): return destination(ofEvent: event)
  case .showUpdate(let version): return destination(ofEvent: updateId(version))
  case .uninstall: return Destination(section: .settings, showsUninstall: true)
  case .check, .checkUpdate, .hideIcon, .review: return nil
  }
}

/// Una notificación, «Ver registro» en la ventana de una alerta y «Ver» en «Sin revisar». nil si habla de varios o de
/// uno que no se pudo leer.
func destination(ofEvent event: String?) -> Destination {
  event == recommendationsId ? Destination(section: .recommendations) : Destination(section: .log, event: event)
}

/// Lo que la persona eligió en «Registro».
final class LogChoice: ObservableObject {
  @Published var event: String?
  @Published var filter = LogFilter.all
  @Published var query = ""
  var scroll = false  // todavía hay que llevar la tabla hasta el evento elegido
}

/// Lo que la persona eligió en la ventana.
final class WindowChoice: ObservableObject {
  /// Al entrar en «Registro», un filtro o una búsqueda de antes podría esconder algo nuevo.
  @Published var section = Section.overview {
    didSet { if section == .log && oldValue != .log { (log.filter, log.query) = (.all, "") } }
  }
  @Published var part = WatchPart.areas
  @Published var settingsPart = SettingsPart.general
  @Published var showsUninstall = false  // todavía hay que bajar «Ajustes» hasta «Desinstalar»
  @Published var showsTraces = false  // el detalle de «Rastros de malware»
  let log = LogChoice()

  /// `wasOpen`: la ventana ya se veía. Entonces pedir «Estado» solo la trae adelante, donde la persona estaba.
  func open(_ destination: Destination, wasOpen: Bool) {
    if !wasOpen { (section, showsTraces) = (.overview, false) }
    // Cerrada, solo se abre en «Protecciones» para contestar lo que se pidió ahí: en la misma parte.
    if !wasOpen && destination.section != .watch { part = .areas }
    if destination.section == .log && (destination.event != nil || section != .log) || !wasOpen {
      (log.event, log.filter, log.query, log.scroll) = (destination.event, .all, "", true)
    }
    if destination.showsUninstall { (settingsPart, showsUninstall) = (.general, true) }
    if destination.section != .overview { section = destination.section }
  }
}

// --- Filas con un estado ---

/// Una fila de «Lo que te está cuidando», o de los permisos en «Ajustes».
struct StateRow: Equatable {
  var name: String
  var detail: String
  var state: Protection
  var word: String

  /// Lo que lee VoiceOver.
  var spoken: String { "\(name), \(word), \(detail)" }
}

extension Protection {
  /// El símbolo de macOS que va junto a la palabra: cada estado tiene otra forma, además de otro color.
  var symbol: String {
    switch self {
    case .good: return "checkmark"
    case .missing: return "exclamationmark.triangle.fill"
    case .stopped: return "xmark.octagon.fill"
    case .behind: return "arrow.down.circle"
    case .unknown: return "questionmark.circle"
    }
  }
}

extension ProtectionRow {
  enum Button { case showDomains, showLists }

  /// Sin el ✓ de la palabra, que se dibuja aparte.
  var shown: StateRow {
    StateRow(name: name, detail: detail, state: state, word: label.replacingOccurrences(of: "✓ ", with: ""))
  }

  /// «Vigilar tu navegador» no tiene botón aquí: el paso a paso para dar el permiso está en «Recomendaciones».
  var button: Button? {
    switch kind {
    case .domains: return .showDomains
    case .lists: return .showLists
    default: return nil
    }
  }
}

// --- «Qué revisa» ---

struct WatchedArea: Equatable {
  var name: String
  var detail: String
  var sections: Set<Int>  // las de la revisión

  var frequency: String { sections.isSubset(of: quickSections) ? "cada 10 s" : "cada 5 min" }
}

let tracesArea = WatchedArea(
  name: "Rastros de malware", detail: "Los archivos que deja un malware conocido.", sections: [8, 11])

/// La sección 9 está en «Dominios».
let watchedAreas = [
  WatchedArea(
    name: "Conexiones y programas abiertos",
    detail: "Servidores y programas de un malware conocido, y navegadores que otro programa puede controlar.",
    sections: [1, 2]),
  WatchedArea(
    name: "Archivos de inicio de la Terminal",
    detail: "Cualquier cambio en ~/.zshrc y otros, líneas sospechosas y contenido escondido.", sections: [4]),
  WatchedArea(
    name: "Lo que arranca solo", detail: "Los programas nuevos que arrancan con la Mac, y los que corren node.",
    sections: [3]),
  WatchedArea(
    name: "Navegadores",
    detail: "Extensiones, perfiles, políticas y modo desarrollador en Chrome, Brave, Edge, Arc y otros. "
      + "Firefox y Safari, no.",
    sections: [5, 6, 7, 12]),
  tracesArea,
  WatchedArea(
    name: "Tareas del editor",
    detail: "Las que corren solas al abrir una carpeta en VS Code, Cursor, Windsurf o VSCodium.", sections: [11]),
  WatchedArea(name: "Protecciones de npm, pnpm, bun y yarn", detail: "Que sigan puestas.", sections: [10]),
  WatchedArea(
    name: "Red y certificados", detail: "Proxy, DNS, acceso remoto y certificados nuevos.", sections: [13]),
]

/// Lo que buscan las secciones 8 y 11 y no está en la lista de `mac-code-guard --list`.
let otherTraces = "También un paquete falso de NVIDIA, un node escondido en ~/.local/bin, un programa escondido en "
  + "~/Library/Caches y la marca que deja en /tmp uno que está corriendo."

// --- «Ajustes» ---

/// Las bases de las direcciones que arma el guard. Las demás salen de un enlace validado o de esta lista.
let osvAddressBase = "https://osv.dev/vulnerability/"
let urlvoidAddressBase = "https://www.urlvoid.com/scan/"
let containerAddress = "https://github.com/apple/container"

/// Lo único que la app abre fuera de ella, además de `Build.link`. Ninguna dirección sale de un archivo.
enum Page: CaseIterable {
  case project, license, changelog, privacy, notifications, lulu
  case appleContainer, colima, osvScanner, osv, debian, node, npm, pnpm, yarn, bun, python, git, hagezi, swift

  var url: URL {
    switch self {
    case .project: return URL(string: projectAddress)!
    case .license: return URL(string: projectAddress + "/blob/main/LICENSE")!
    case .changelog: return URL(string: projectAddress + "/blob/main/CHANGELOG.md")!
    case .privacy: return URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles")!
    case .notifications: return URL(string: "x-apple.systempreferences:com.apple.Notifications-Settings.extension")!
    case .lulu: return URL(string: "https://objective-see.org/products/lulu.html")!
    case .appleContainer: return URL(string: containerAddress)!
    case .colima: return URL(string: "https://github.com/abiosoft/colima")!
    case .osvScanner: return URL(string: "https://github.com/google/osv-scanner")!
    case .osv: return URL(string: "https://osv.dev")!
    case .debian: return URL(string: "https://www.debian.org")!
    case .node: return URL(string: "https://nodejs.org")!
    case .npm: return URL(string: "https://www.npmjs.com")!
    case .pnpm: return URL(string: "https://pnpm.io")!
    case .yarn: return URL(string: "https://yarnpkg.com")!
    case .bun: return URL(string: "https://bun.sh")!
    case .python: return URL(string: "https://www.python.org")!
    case .git: return URL(string: "https://git-scm.com")!
    case .hagezi: return URL(string: "https://github.com/hagezi/dns-blocklists")!
    case .swift: return URL(string: "https://www.swift.org")!
    }
  }
}

/// Lo que dice el menú donde se elige la espera.
func choiceText(_ days: Int) -> String { daysText(days) + (days == 7 ? " (recomendado)" : "") }

func waitDetail(_ wait: Wait) -> String {
  if wait.days == nil { return "No se pudo leer el número que elegiste, y mientras tanto son 7 días. Elígelo otra vez." }
  return "Una versión maliciosa se suele descubrir en pocos días. Vale para npm, pnpm, bun y yarn. Con yarn\u{a0}1, solo desde "
    + "una Terminal con npm-guard."
}

/// La persona eligió otro número.
struct WaitChange: Equatable {
  var was: Int?  // nil: el de antes está dañado
  var days: Int

  /// Los que valían hasta ahora: con el archivo dañado son 7.
  var old: Int { was ?? 7 }
  var button: String { "Esperar \(daysText(days))" }

  /// Lo que se confirma antes de que salga el cuadro de contraseña.
  var question: (title: String, text: String) {
    // Puede: macOS la recuerda unos minutos.
    let password = "\n\nmacOS puede pedirte la contraseña. Así ningún programa puede cambiarlo sin que lo sepas."
    if days == old { return ("¿Esperar \(daysText(days))?", "Reemplaza el número que no se pudo leer." + password) }
    return (
      "¿Esperar \(daysText(days)) en lugar de \(daysText(old))?",
      (days < old ? "Habrá menos tiempo para que alguien descubra una versión maliciosa antes de que la instales."
        : "Los arreglos de seguridad también tardarán más en llegarte.") + password
    )
  }
}

extension Build {
  /// Lo que va debajo de la lista de secciones.
  var line: String { "Versión \(version ?? "desconocida")" + (short.map { " · \($0)" } ?? "") }
}

/// «1.1.0, la más nueva» solo si lo dice una búsqueda reciente que salió bien.
func versionText(_ build: Build, _ update: Update, now: Date) -> String {
  if let version = update.newer(than: build.version) { return updateTitle(version) }
  return (build.version ?? "Desconocida") + (update.isNewest(build.version, now: now) ? ", la más nueva" : "")
}

/// A dónde va «Qué cambió». nil: a la página `changelog`.
func whatChanged(_ build: Build, _ update: Update) -> Destination? {
  update.newer(than: build.version).map { destination(ofEvent: updateId($0)) }
}

/// La misma respuesta que en «Estado»: la fila de «Vigilar tu navegador», con su detalle. Apagada no falta nada.
func permissionRow(_ rows: [ProtectionRow]) -> StateRow? {
  rows.first(where: { $0.kind == .browserWatch })?.shown
}

/// nil: todavía no se le ha preguntado a macOS.
func notificationsRow(isAllowed: Bool?) -> StateRow {
  StateRow(
    name: "Notificaciones", detail: "Sin ellas, solo las alertas se muestran, en su propia ventana.",
    state: isAllowed.map { $0 ? .good : .missing } ?? .unknown,
    word: isAllowed.map { $0 ? "Encendidas" : "Apagadas" } ?? "No se sabe")
}
