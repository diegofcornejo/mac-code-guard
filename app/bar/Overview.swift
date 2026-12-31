// Lo que dice la sección «Estado»: qué hacer primero, qué está cuidando a la persona y qué falta. Decide con lo que lee
// Model.swift, y tampoco usa la pantalla.
//
// Nunca un ✓ sin haber mirado: con cualquier duda, «No se sabe».

import Foundation

// --- Lo que te está cuidando ---

enum Protection { case good, missing, stopped, unknown, behind }

struct ProtectionRow: Equatable {
  enum Kind: CaseIterable { case watch, npmGuard, wait, clonePrompt, domains, browserWatch, lists }

  var kind: Kind
  var state: Protection
  var name: String
  var detail: String
  var label: String
}

extension ProtectionRow.Kind {
  fileprivate func name(_ wait: Wait) -> String {
    switch self {
    case .watch: return "Vigilancia de la Mac"
    case .npmGuard: return "npm-guard"
    case .wait: return wait.days.map { "Espera de \(daysText($0))" } ?? "Espera antes de instalar"
    case .clonePrompt: return "Pregunta antes de clonar (clone-guard)"
    case .domains: return "Dominios bloqueados"
    case .browserWatch: return "Vigilar tu navegador"
    case .lists: return "Listas de dominios"
    }
  }

  fileprivate func label(_ state: Protection) -> String {
    switch (state, self) {
    case (.missing, _): return "Falta"
    case (.stopped, _): return "Detenida"
    case (.unknown, _): return "No se sabe"
    case (.behind, _): return "Hay listas nuevas"  // hoy, solo la fila de las listas
    case (.good, .watch), (.good, .wait), (.good, .clonePrompt), (.good, .browserWatch): return "✓ Activa"
    case (.good, .npmGuard): return "✓ Activo"
    case (.good, .domains): return "✓ Bloqueados"
    case (.good, .lists): return "✓ Al día"
    }
  }

  /// La sección que lo revisa, los códigos con los que avisa que falta, y los de lo que no se pudo mirar o no se
  /// entendió. nil: no sale de los hallazgos.
  var source: (section: Int, missing: Set<String>, unseen: Set<String>)? {
    let failed: Set = ["blocked", "check_failed"]
    switch self {
    case .watch, .clonePrompt, .browserWatch, .lists: return nil
    case .npmGuard:
      // Lo que no se entiende de pnpm o de bun no dice nada de esta fila.
      return (
        10, ["npm_guard_missing", "npm_scripts_unguarded", "npm_scripts_allowed", "yarn_scripts_unguarded"],
        failed.union(["npm_settings_not_understood", "yarn_settings_not_understood"])
      )
    case .wait:
      return (
        10,
        [
          "npm_age_missing", "pnpm_age_missing", "bun_age_missing", "yarn_age_missing", "npm_wait_canceled",
          "pnpm_wait_canceled", "yarn_wait_canceled",
        ],
        failed.union(["npm_settings_not_understood", "yarn_settings_not_understood", "settings_not_understood"])
      )
    case .domains: return (9, ["hosts_unblocked"], failed)
    }
  }

  /// Lo abierto que la deja en duda, también si está revisado.
  func unseen(in open: OpenList) -> [OpenEvent] {
    guard let source else { return [] }
    return open.sorted.filter { $0.event.section == source.section && source.unseen.contains($0.code) }
  }
}

/// Lo que se revisa y no tiene su propia fila, con las palabras de la fila de la vigilancia y de «Qué revisa».
private let otherParts: [(name: String, sections: Set<Int>)] = [
  ("conexiones", [1]), ("programas abiertos", [2]), ("archivos de inicio", [4]), ("lo que arranca solo", [3]),
  ("navegadores", [5, 6, 7, 12]), ("rastros de malware", [8, 11]), ("tareas del editor", [11]),
  ("red y certificados", [13]),
]

/// Siempre las siete filas. `list` es lo que dijo `mac-code-guard --list --json`, o nil si no se sabe. `browserWatch` es
/// la opción de «Vigilar tu navegador», que no sale de los hallazgos.
func protections(
  _ status: GuardStatus?, open: OpenList, check: CheckState, list: WatchList?, wait: Wait, now: Date,
  sandbox: SandboxState? = nil, lists: ListsCheck? = nil, browserWatch: Bool = false, npmGuard: Bool? = true
) -> [ProtectionRow] {
  let hasSignal = status != nil && isRecent(status!.ts, now: now) && !isSilent(status!, check)
  return ProtectionRow.Kind.allCases.map { kind in
    if kind == .clonePrompt {
      let (state, label, detail) = clonePromptLook(sandbox, hasSignal)
      return ProtectionRow(kind: kind, state: state, name: kind.name(wait), detail: detail, label: label)
    }
    if kind == .lists {
      let (state, label, detail) = listsLook(lists, hasSignal, now: now)
      return ProtectionRow(kind: kind, state: state, name: kind.name(wait), detail: detail, label: label)
    }
    if kind == .browserWatch {
      let (state, label, detail) = browserWatchLook(browserWatch, status?.fda)
      return ProtectionRow(kind: kind, state: state, name: kind.name(wait), detail: detail, label: label)
    }
    let (state, detail) = look(at: kind, status, open, check, list, wait, now)
    if kind == .npmGuard && npmGuard != true {
      let off = npmGuard == false
      let note = off ? "Se enciende en Ajustes. Yarn 1 no espera ni filtra scripts." : "No se pudo leer la preferencia."
      let result: Protection = state == .missing ? .missing : (off ? state : .unknown)
      return ProtectionRow(kind: kind, state: result, name: kind.name(wait),
                           detail: state == .good ? note : "\(note) \(detail)",
                           label: off ? "Apagado" : kind.label(result))
    }
    return ProtectionRow(kind: kind, state: state, name: kind.name(wait), detail: detail, label: kind.label(state))
  }
}

private func listNames(_ names: [String]) -> String {
  if names.count <= 1 { return names.first ?? "" }
  return names.dropLast().joined(separator: ", ") + " y " + (names.last ?? "")
}

/// La fila de la pregunta al clonar: apagada no es un problema; venir así es lo normal.
private func clonePromptLook(_ sandbox: SandboxState?, _ hasSignal: Bool) -> (Protection, String, String) {
  guard let sandbox else {
    if !hasSignal { return (.unknown, "No se sabe", "La vigilancia no está dando datos.") }
    return (.good, "Apagada", "Se enciende en Ajustes.")
  }
  guard sandbox.engine != nil else {
    return (.unknown, "Apagada", "Necesita un sandbox. Se descarga en Ajustes.")
  }
  guard sandbox.clonePrompt else { return (.good, "Apagada", "Se enciende en Ajustes.") }
  let agents = sandbox.agents.filter { $0.installed && $0.enabled && !$0.needsApproval }.map(\.name)
  let pending = sandbox.agents.first { $0.installed && $0.enabled && $0.needsApproval }?.name
  var detail = "En tu Terminal" + (agents.isEmpty ? "" : ", " + listNames(agents)) + "."
  if let pending { detail += " En \(pending) falta tu aprobación." }
  return (.good, "✓ Activa", detail)
}

/// La fila de «Vigilar tu navegador»: apagada no es un problema, y encendida sin el permiso se dice sin urgencia; el paso
/// a paso está en «Recomendaciones». Es solo información: no es `urgent` ni cambia el candado.
private func browserWatchLook(_ browserWatch: Bool, _ fda: Bool?) -> (Protection, String, String) {
  switch browserWatchCard(browserWatch: browserWatch, fda: fda) {
  case .off: return (.good, "Apagada", "No lee tus navegadores. Se enciende en «Recomendaciones».")
  case .on: return (.good, "✓ Activa", "Revisa las extensiones y el modo desarrollador de tus navegadores.")
  case .needsPermission:
    return (
      .missing, "Falta el permiso", "Necesita el Acceso total al disco, y el paso a paso está en «Recomendaciones»."
    )
  }
}

/// Lo que dura una búsqueda de listas nuevas antes de que su ✓ deje de valer: son cada 6 horas, y como en
/// `Update.isNewest`, una de hace dos días no demuestra nada de ahora.
private let listsRecent = 48 * 3600.0  // segundos

/// La fila de las listas de dominios: se mira lo que dijo la última búsqueda de listas nuevas, que hace el mismo agente
/// de cada 6 horas. Sin una búsqueda buena y reciente no hay ✓: si falló dice por qué, y una hora futura no demuestra
/// nada.
private func listsLook(_ lists: ListsCheck?, _ hasSignal: Bool, now: Date) -> (Protection, String, String) {
  guard hasSignal else { return (.unknown, "No se sabe", "La vigilancia no está dando datos.") }
  // Los nombres como se ven en «Protecciones › Listas»: «known.txt».
  func names(_ found: [String]) -> String {
    joined(Array(found.prefix(2)) + (found.count > 2 ? ["\(found.count - 2) más"] : []))
  }
  let unknown = "No se sabe"
  guard let lists else { return (.unknown, unknown, "Todavía no se buscaron listas nuevas.") }
  // La última búsqueda falló: lo que se sabía de la anterior puede ser viejo, y lo dice.
  if let error = lists.error {
    return (.unknown, unknown, "No se pudo buscar si hay listas nuevas: «\(oneLine(error, 200))».")
  }
  guard let checked = lists.checked, checked <= now else {
    return (.unknown, unknown, "Todavía no se buscaron listas nuevas.")
  }
  guard (0..<listsRecent).contains(now.timeIntervalSince(checked)) else {
    return (.unknown, unknown, "La última búsqueda fue \(ago(checked, now: now)). Si sigue así, mira el registro.")
  }
  let when = "La última búsqueda fue \(ago(checked, now: now))."
  guard !lists.available.isEmpty else {
    return (.good, "✓ Al día", "\(when) No hay listas nuevas.")
  }
  return (.behind, "Hay listas nuevas", "Cambian \(names(lists.available)). \(when)")
}

private func look(
  at kind: ProtectionRow.Kind, _ status: GuardStatus?, _ open: OpenList, _ check: CheckState, _ list: WatchList?,
  _ wait: Wait, _ now: Date
) -> (Protection, String) {
  let noData = (Protection.unknown, "La vigilancia no está dando datos.")
  guard let status else { return noData }
  guard isRecent(status.ts, now: now) else {
    return kind == .watch ? (.stopped, "Tu Mac no se está revisando.") : noData
  }
  if isSilent(status, check) { return noData }
  let unchecked = uncheckedSections(status, open), isDone = isRecent(status.fullTs, now: now)
  if let source = kind.source {
    // Lo que falta va antes que cualquier duda, también si la persona lo marcó como revisado: sigue faltando.
    if let missing = describe(open.sorted.filter { source.missing.contains($0.code) }) { return (.missing, missing) }
    if kind == .wait && wait.days == nil {
      return (.unknown, "No se pudo leer el número que elegiste. Elígelo otra vez en «Ajustes».")
    }
    let unseen = describe(kind.unseen(in: open))
    if unseen != nil || !isDone || unchecked.contains(source.section) {
      return (.unknown, unseen ?? "Esa parte está sin revisar. Si sigue así en unos minutos, mira el registro.")
    }
  }
  switch kind {
  case .clonePrompt, .lists, .browserWatch: return (.good, "")  // estas filas se miran aparte, no con los hallazgos
  case .watch:
    if let unseen = describe(unchecked, isDone: isDone) { return (.unknown, unseen) }
    return (.good, "Conexiones, programas abiertos y archivos de inicio, cada 10 segundos. Lo demás, cada 5 minutos.")
  case .npmGuard:
    return (.good, "Revisa los paquetes y los proyectos antes de instalarlos, en una Terminal con zsh.")
  case .wait:
    guard wait.isSeen(by: status.fullTs) else {
      return (.unknown, "El número cambió, y falta revisarlo. Si sigue así en unos minutos, mira el registro.")
    }
    // Las versiones de `_npm_guard_minimum`: las de antes no hacen caso de la espera, y la vigilancia no las mira.
    return (
      .good, "npm 11.19, pnpm 11, bun 1.3 y yarn 4.10, o más nuevos, no instalan versiones recién publicadas. "
        + "yarn\u{a0}1, solo desde una Terminal con npm-guard."
    )
  case .domains: return (.good, countDomains(list))
  }
}

/// Qué no se pudo revisar de lo que no tiene su propia fila. nil si se revisó todo. Sin una revisión completa reciente, o
/// si no se pudo nada, no hay lista que valga: sería casi todo.
private func describe(_ unchecked: Set<Int>, isDone: Bool) -> String? {
  let parts = otherParts.filter { !$0.sections.isDisjoint(with: unchecked) }.map(\.name)
  if !isDone || parts.count == otherParts.count {
    return "Está activa, pero hay partes sin revisar. Si sigue así en unos minutos, mira el registro."
  }
  if parts.isEmpty { return nil }
  let names = joined(parts.prefix(2) + (parts.count > 2 ? ["\(parts.count - 2) más"] : []))
  return "Está activa, pero no se pudo revisar: \(names). Mira el registro."
}

/// El título del primero, y cuántos más hay. nil si no hay ninguno.
private func describe(_ items: [OpenEvent]) -> String? {
  guard let first = items.first else { return nil }
  return oneLine(first.event.title, 200) + (items.count > 1 ? " y \(items.count - 1) más" : "")
}

/// «2 del repositorio y 1 tuyo.»
private func countDomains(_ list: WatchList?) -> String {
  guard let list else { return "Tu Mac no abre los de la lista." }
  let own = list.error == nil ? list.domains.count { $0.own } : 0
  let others = own > 0 ? " y \(own) \(own == 1 ? "tuyo" : "tuyos")" : ""
  return "\(list.domains.count { !$0.own }) del repositorio\(others)."
}

// --- Lo que va encima de las filas ---

struct Overview: Equatable {
  var state: IconState      // el candado. Es el del ícono, menos si la vigilancia no contesta
  var title: String
  var note: String
  var urgent: Urgent?       // si hay algo, «Revisar ahora» no se destaca
  var waiting: [OpenEvent]  // «Sin revisar». Vacío: no se muestra
  var rows: [ProtectionRow]

  /// Los que se muestran, para que no empujen lo demás.
  var first: ArraySlice<OpenEvent> { waiting.prefix(3) }
  var more: String? { waiting.count > first.count ? "y \(waiting.count - first.count) más" : nil }
}

/// Qué hacer primero.
struct Urgent: Equatable {
  /// `stopped` es también un archivo de datos que no se puede leer, con la vigilancia funcionando: el candado lo elige
  /// `Overview.state`.
  enum Kind { case alert, stopped, permission, slow, setup }

  var kind: Kind
  var title: String  // en negrita
  var text: String
  var canFinish = false  // si solo falta pulsar «Terminar la instalación»
}

/// Lo mismo que ALERT_STEPS, en common.zsh y en advice.py. Está escrito aquí y no sale del evento, porque cualquier
/// programa puede escribir en la carpeta de datos.
private let alertSteps = """
  desconecta la Mac de internet, no escribas contraseñas en ella y no borres nada. \
  Desde otro equipo, cambia tus contraseñas y cierra tus sesiones.
  """

func overview(
  _ summary: Summary, status: GuardStatus?, open: OpenList, advice: Advice?, check: CheckState, list: WatchList?,
  wait: Wait, now: Date, sandbox: SandboxState? = nil, lists: ListsCheck? = nil, browserWatch: Bool = false,
  npmGuard: Bool? = true
) -> Overview {
  // Sin una respuesta, «Todo limpio» o «No es una emergencia» contradirían las filas. Una alerta de verdad sigue primero.
  let isReal = summary.state == .alert && !isOnlyATest(open)
  let isQuiet = !isReal && status.map { isSilent($0, check) } ?? false
  let hasWarning = open.waiting.contains { $0.event.level == .aviso }
  let isCalm = hasWarning && summary.state != .alert && summary.state != .stale && !isQuiet
  return Overview(
    state: isQuiet ? .stale : summary.state,
    title: isQuiet && summary.state != .stale ? "La vigilancia no responde" : summary.message,
    note: (isCalm ? "No es una emergencia. " : "") + "Última revisión completa: \(summary.lastCheck)",
    urgent: findUrgent(summary, status, open, advice, isQuiet: isQuiet, browserWatch: browserWatch),
    waiting: open.waiting,
    rows: protections(
      status, open: open, check: check, list: list, wait: wait, now: now, sandbox: sandbox, lists: lists,
      browserWatch: browserWatch, npmGuard: npmGuard))
}

private func findUrgent(
  _ summary: Summary, _ status: GuardStatus?, _ open: OpenList, _ advice: Advice?, isQuiet: Bool, browserWatch: Bool
) -> Urgent? {
  func explain(_ advice: Advice, _ kind: Urgent.Kind) -> Urgent {
    let action = advice.action.prefix(1).uppercased() + advice.action.dropFirst()
    return Urgent(kind: kind, title: advice.title + ".", text: "\(advice.reason) \(action)")
  }
  let isAlert = summary.state == .alert, isTest = isAlert && isOnlyATest(open)
  if isAlert && !isTest { return Urgent(kind: .alert, title: "Haz esto ahora:", text: alertSteps) }
  if let advice, advice.kind == .stopped { return explain(advice, .stopped) }
  // El permiso es de «Vigilar tu navegador»: apagada no hay nada que reclamar, y el paso a paso vive en «Recomendaciones».
  if status?.fda == false && browserWatch {
    return Urgent(
      kind: .permission, title: "Falta el permiso de Acceso total al disco.",
      text: "Se da en Ajustes del Sistema, en Privacidad y seguridad.")
  }
  if let advice { return explain(advice, .slow) }  // después del permiso: esto se arregla solo
  // Al final: con cualquiera de las de arriba, «No tienes que hacer nada» sería falso.
  if isTest && !isQuiet {
    return Urgent(kind: .alert, title: "Es una alerta de prueba.", text: "No tienes que hacer nada.")
  }
  return summary.state == .setup ? findSetupStep(status, open) : nil
}

/// Qué falta para terminar la instalación. Es lo que miraría `--finish-install` (`verdict`, en events.py), que decide de
/// verdad: un cambio no la detiene, y marcar como revisado algo que no se pudo mirar no alcanza.
private func findSetupStep(_ status: GuardStatus?, _ open: OpenList) -> Urgent {
  let count = open.waiting.count { $0.event.level == .aviso && $0.code != "blocked" }
  if count > 0 {
    return Urgent(
      kind: .setup, title: "Falta que confirmes \(Level.aviso.counted(count)).",
      text: "Pulsa «Ver» y lee qué es. Si lo reconoces, márcalo como revisado; si no, haz lo que dice ahí. "
        + "Después termina aquí la instalación.")
  }
  if status?.incomplete != false || open.damaged || open.entries.values.contains(where: { $0.code == "blocked" }) {
    return Urgent(
      kind: .setup, title: "Hay algo que no se pudo revisar.",
      text: "En «Registro» dice qué faltó y qué hacer. Cuando esté arreglado, pulsa «Revisar ahora» para seguir con la "
        + "instalación.")
  }
  return Urgent(
    kind: .setup, title: "Solo falta un paso.",
    text: "No queda nada por confirmar. Al terminar, mac-code-guard guarda cómo está tu Mac hoy, para avisarte de lo que "
      + "cambie.", canFinish: true)
}

/// Si todas las alertas que esperan son de prueba. Con la lista dañada, o si se perdió algo de ella, puede haber otra
/// que no se ve.
private func isOnlyATest(_ open: OpenList) -> Bool {
  let alerts = open.waiting.filter { $0.event.level == .alerta }
  return !alerts.isEmpty && alerts.allSatisfy { $0.event.section == 0 }
    && !open.damaged && !open.waiting.contains { $0.code == "pending_lost" }
}
