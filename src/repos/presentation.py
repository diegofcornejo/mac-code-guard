"""Modelo y texto del informe de un repositorio.

El motor entrega datos estructurados; aquí se agrupan, se cuentan y se dibujan para la Terminal y para la
ventana. Nada de lo que vino del repositorio se toma como una orden: se limpia y se marca con «│».
"""
import re
from collections import Counter
from datetime import date
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple
from urllib.parse import urlsplit

from findings import _clean, _visible, _wide

SEVERITIES = ("critical", "high", "medium", "low", "unknown")
SEVERITY_RANK = {name: rank for rank, name in enumerate(SEVERITIES)}
SEVERITY_LABEL = {"critical": "Crítica", "high": "Alta", "medium": "Media", "low": "Baja", "unknown": "Sin clasificar"}
SEVERITY_BADGE = {"critical": "CRÍTICA", "high": "ALTA", "medium": "MEDIA", "low": "BAJA", "unknown": "SIN CLASIFICAR"}
CONCLUSION_TITLE = {
    "nothing": "NO SE ENCONTRÓ NADA SOSPECHOSO",
    "review": "REVISAR ANTES DE CLONAR",
    "no": "NO LO CLONES (RECOMENDACIÓN)",
}
LAST = "El análisis no garantiza que el código sea seguro."
DATA_NOTES = (
    "Las líneas con │ contienen datos externos.",
    "Los dominios usan [.] para evitar enlaces activos.",
    LAST,
)
NOT_INSTALLED = "No se instalaron las dependencias: no se sabe qué harían al instalarse."


def _get(one: Any, name: str, default: Any = "") -> Any:
    if isinstance(one, Mapping):
        value = one.get(name, default)
    else:
        value = getattr(one, name, default)
    return default if value is None else value


def _severity(value: Any) -> str:
    text = str(value or "").strip().lower()
    return {"moderate": "medium"}.get(text, text) if text in (*SEVERITIES, "moderate") else "unknown"


def _natural_version(text: str):
    return tuple(int(piece) if piece.isdigit() else piece for piece in re.split(r"(\d+)", text))


def _display_repo(address: Any) -> str:
    text = str(address or "").strip()
    if not text:
        return ""
    if "://" in text or text.startswith("git@"):
        try:
            if "://" in text:
                path = urlsplit(text).path
            else:
                path = text.split(":", 1)[1]
        except ValueError:
            path = text
        path = path.strip("/")
        if path.endswith(".git"):
            path = path[:-4]
        parts = [part for part in path.split("/") if part]
        if len(parts) >= 2:
            return "/".join(parts[-2:])
    return _clean(text, 120)


def _sentences(text: str) -> List[str]:
    """Notas separadas: una oración por línea cuando el texto trae varias."""
    cleaned = str(text or "").strip()
    if not cleaned:
        return []
    return [part for part in re.split(r"(?<=[.!?])\s+(?=[A-ZÁÉÍÓÚÑ¡¿])", cleaned) if part]


def _wrap(text: str, width: int, first: str = "", rest: str = "") -> List[str]:
    words = _visible(str(text or "")).split()
    if not words:
        return []
    lines: List[str] = []
    prefix, line = first, ""
    room = max(10, width - _wide(prefix))
    for word in words:
        if line and _wide(line) + 1 + _wide(word) <= room:
            line += " " + word
            continue
        if line:
            lines.append(prefix + line)
            prefix, room, line = rest, max(10, width - _wide(rest)), ""
        if _wide(word) <= room:
            line = word
            continue
        piece = ""
        for letter in word:
            if piece and _wide(piece) + _wide(letter) > room:
                lines.append(prefix + piece)
                prefix, room, piece = rest, max(10, width - _wide(rest)), ""
            piece += letter
        line = piece
    if line:
        lines.append(prefix + line)
    return lines


def _plural(number: int, one: str, many: str) -> str:
    return f"{number} {one if number == 1 else many}"


def _percent(part: int, total: int) -> str:
    value = f"{100.0 * part / total:.1f}"
    return value.replace(".", ",") + " %"


def _coverage(source: Mapping) -> Dict[str, Any]:
    raw = source.get("coverage") or {}
    if not isinstance(raw, Mapping):
        raw = {}

    def count_pair(block: Mapping, left="checked", right="total"):
        try:
            done = max(0, int(block.get(left, block.get("complete", block.get("verified", 0))) or 0))
            total = max(0, int(block.get(right, 0) or 0))
        except (TypeError, ValueError):
            done, total = 0, 0
        return done, total

    osv_raw = raw.get("osv") if isinstance(raw.get("osv"), Mapping) else {}
    osv_done, osv_total = count_pair(osv_raw)
    try:
        malicious = max(0, int(osv_raw.get("flagged_malicious", osv_raw.get("malicious", 0)) or 0))
    except (TypeError, ValueError):
        malicious = 0
    if osv_total == 0:
        osv_status = "not_applicable"
    elif osv_done >= osv_total:
        osv_status = "complete"
    else:
        osv_status = "partial"

    dates_raw = raw.get("direct_version_dates") if isinstance(raw.get("direct_version_dates"), Mapping) else {}
    dates_done, dates_total = count_pair(dates_raw, "verified", "total")
    dates_status = "not_applicable" if dates_total == 0 else ("complete" if dates_done >= dates_total else "partial")

    domain_raw = raw.get("domain_scan") if isinstance(raw.get("domain_scan"), Mapping) else {}
    domain_status = str(domain_raw.get("status", "") or "")
    if not domain_status:
        domain_done, domain_total = count_pair(domain_raw, "complete", "total")
        domain_status = "not_applicable" if domain_total == 0 else ("complete" if domain_done >= domain_total else "partial")
    else:
        domain_done, domain_total = count_pair(domain_raw, "complete", "total")

    install_raw = raw.get("installation")
    if isinstance(install_raw, Mapping):
        install = dict(install_raw)
        install.setdefault("status", "omitted")
    elif isinstance(install_raw, str):
        add = install_raw
        if add == "blocked_no_internet":
            install = {"status": "error", "reason": "network_unavailable"}
        elif add in ("complete", "completed", "ok"):
            install = {"status": "complete"}
        elif add in ("partial", "incomplete"):
            install = {"status": "partial"}
        elif add in ("omitted", "not_requested", "not_applicable", "unavailable", "not_authorized"):
            install = {"status": add}
        elif add in ("error", "failed"):
            install = {"status": "error", "reason": "unknown"}
        else:
            install = {"status": add or "omitted"}
    else:
        install = {"status": "omitted"}

    traffic_raw = raw.get("network_capture")
    if isinstance(traffic_raw, Mapping):
        traffic = dict(traffic_raw)
    else:
        traffic = {"status": str(traffic_raw or "complete")}

    return {
        "osv": {"status": osv_status, "completed": osv_done, "total": osv_total, "flagged_malicious": malicious},
        "publication": {"status": dates_status, "completed": dates_done, "total": dates_total},
        "domain_scan": {"status": domain_status, "completed": domain_done, "total": domain_total},
        "installation": install,
        "network_capture": traffic,
    }


def _review_count(group: Mapping) -> int:
    rule = group.get("rule")
    if rule == "listed_domains":
        refs = group.get("references")
        return len(refs) if isinstance(refs, list) else 0
    if rule == "recent_versions":
        packages = group.get("packages")
        return len(packages) if isinstance(packages, list) else 0
    if rule == "git_hooks":
        return 1
    if isinstance(group.get("count"), int):
        return max(0, group["count"])
    items = group.get("items") or group.get("evidence")
    return len(items) if isinstance(items, list) and items else 1


def _review(groups: Any) -> Dict[str, Any]:
    rows = []
    for group in groups if isinstance(groups, list) else ():
        if not isinstance(group, Mapping):
            continue
        one = dict(group)
        one["count"] = _review_count(one)
        rows.append(one)
    order = {"listed_domains": 0, "git_hooks": 1, "recent_versions": 2}
    rows.sort(key=lambda one: (order.get(one.get("rule"), 9), str(one.get("rule", ""))))
    for one in rows:
        lines = _review_lines(one, 200, 5)
        if lines:
            one["heading"] = lines[0]
            one["evidence"] = [line[2:] for line in lines[1:] if line.startswith("│ ")]
            one["notes"] = [line for line in lines[1:] if not line.startswith("│ ")]
    return {"warnings": sum(one["count"] for one in rows), "groups": rows}


def _vulnerabilities(matches: Any, min_severity: Optional[str]) -> Tuple[Dict[str, Any], int]:
    rows = []
    index = 0
    for match in matches if isinstance(matches, list) else ():
        if not isinstance(match, Mapping):
            continue
        if match.get("malware") is True:
            continue
        identifier = str(match.get("id", match.get("identifier", "")) or "").strip()
        severity = _severity(match.get("severity"))
        row = {
            "_index": index,
            "ecosystem": _clean(str(match.get("ecosystem", "") or ""), 80),
            "package": _clean(str(match.get("package", "") or ""), 214),
            "version": _clean(str(match.get("version", "") or ""), 64),
            "identifier": identifier,
            "severity": severity,
            "date": _clean(str(match.get("date", match.get("published", "")) or ""), 20),
            "title": _clean(str(match.get("title", match.get("summary", "")) or ""), 4096),
            "url": str(match.get("url", match.get("link", "")) or ""),
            "source": _clean(str(match.get("source", "OSV") or "OSV"), 40),
            "paths": [str(one) for one in match.get("paths", []) if isinstance(one, str)][:20]
            if isinstance(match.get("paths"), list) else [],
        }
        if isinstance(match.get("path"), str) and match["path"]:
            row["paths"].append(match["path"])
        rows.append(row)
        index += 1

    id_severity: Dict[str, str] = {}
    for row in rows:
        identifier = row["identifier"]
        if not identifier:
            continue
        current = id_severity.get(identifier)
        if current is None or SEVERITY_RANK[row["severity"]] < SEVERITY_RANK[current]:
            id_severity[identifier] = row["severity"]

    unique_matches = []
    seen = set()
    for row in rows:
        key = (row["identifier"] or ("~missing", row["_index"]), row["ecosystem"], row["package"], row["version"])
        if key in seen:
            for old in unique_matches:
                if (old["identifier"] or ("~missing", old["_index"]), old["ecosystem"], old["package"],
                        old["version"]) == key:
                    old["paths"] = list(dict.fromkeys([*old["paths"], *row["paths"]]))
                    break
            continue
        seen.add(key)
        if row["identifier"]:
            row["severity"] = id_severity.get(row["identifier"], row["severity"])
        unique_matches.append(row)

    package_names = {(one["ecosystem"], one["package"]) for one in unique_matches}
    package_versions = {(one["ecosystem"], one["package"], one["version"]) for one in unique_matches}
    unique_ids = set(id_severity)
    severity_counts = {name: 0 for name in SEVERITIES}
    for identifier in unique_ids:
        severity_counts[id_severity[identifier]] += 1

    threshold = SEVERITY_RANK.get(_severity(min_severity), None) if min_severity else None
    if threshold is not None and min_severity == "unknown":
        threshold = None

    def visible(severity: str) -> bool:
        if threshold is None:
            return True
        return severity in ("critical", "high", "medium", "low") and SEVERITY_RANK[severity] <= threshold

    packages: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for row in unique_matches:
        if not visible(row["severity"]):
            continue
        pkey = (row["ecosystem"], row["package"])
        package = packages.setdefault(pkey, {
            "ecosystem": row["ecosystem"], "name": row["package"],
            "versions": set(), "advisories": {},
        })
        advkey = row["identifier"] or ("~missing", row["_index"])
        advisory = package["advisories"].setdefault(advkey, {
            "id": row["identifier"] or None,
            "severity": row["severity"],
            "source": row["source"],
            "versions": set(),
            "dates": set(),
            "titles": [],
            "urls": [],
            "paths": [],
        })
        advisory["versions"].add(row["version"])
        if row["date"]:
            advisory["dates"].add(row["date"])
        if row["title"] and row["title"] not in advisory["titles"]:
            advisory["titles"].append(row["title"])
        if row["url"] and row["url"] not in advisory["urls"]:
            advisory["urls"].append(row["url"])
        advisory["paths"] = list(dict.fromkeys([*advisory["paths"], *row["paths"]]))
        package["versions"].add(row["version"])

    output_packages = []
    for package in packages.values():
        advisories = []
        counts = {name: 0 for name in SEVERITIES}
        for advisory in package["advisories"].values():
            counts[advisory["severity"]] += 1
            advisories.append({
                "id": advisory["id"],
                "severity": advisory["severity"],
                "source": advisory["source"],
                "versions": sorted(advisory["versions"], key=_natural_version),
                "date": max(advisory["dates"]) if advisory["dates"] else "",
                "title": advisory["titles"][0] if advisory["titles"] else "",
                "url": advisory["urls"][0] if advisory["urls"] else "",
                "paths": advisory["paths"],
            })
        advisories.sort(key=lambda one: (SEVERITY_RANK.get(one["severity"], 9), str(one["id"] or "")))
        versions = sorted({version for advisory in advisories for version in advisory["versions"]},
                          key=_natural_version)
        output_packages.append({
            "ecosystem": package["ecosystem"],
            "name": package["name"],
            "versions": versions,
            "advisories": advisories,
            "severity_counts": counts,
        })

    def package_key(package):
        counts = package["severity_counts"]
        return (-counts["critical"], -counts["high"], -counts["medium"], -counts["low"], -counts["unknown"],
                package["ecosystem"].lower(), package["name"].lower())

    output_packages.sort(key=package_key)
    shown_ids = len(unique_ids)
    if threshold is not None:
        shown_ids = sum(1 for identifier in unique_ids if visible(id_severity[identifier]))
    return {
        "unique_ids": len(unique_ids),
        "package_names": len(package_names),
        "package_versions": len(package_versions),
        "version_matches": len(unique_matches),
        "severity_counts": severity_counts,
        "packages": output_packages,
    }, shown_ids


def _domain_context(value: Any) -> Dict[str, Any]:
    if not isinstance(value, Mapping):
        return {}
    result = {}
    for key in ("reported_age_months", "reported_unregistered", "registration_date_unknown"):
        item = value.get(key)
        if isinstance(item, Mapping):
            result[key] = dict(item)
        elif isinstance(item, list):
            result[key] = [str(one) for one in item if isinstance(one, str)]
    return result


def _decision(source: Mapping, vulnerabilities: Mapping, coverage: Mapping, review: Mapping) -> Dict[str, str]:
    if "decision" in source and isinstance(source.get("decision"), Mapping):
        raw = source["decision"]
        recommendation = str(raw.get("recommendation", "review"))
        analysis = str(raw.get("analysis", source.get("analysis", "complete")))
        clone = str(raw.get("clone", source.get("clone", "pending")))
        return {"recommendation": recommendation, "analysis": analysis, "clone": clone}
    recommendation = str(source.get("conclusion", "review"))
    if recommendation not in CONCLUSION_TITLE:
        recommendation = "review"
    analysis = str(source.get("analysis", "complete"))
    clone = str(source.get("clone", "pending"))
    return {"recommendation": recommendation, "analysis": analysis, "clone": clone}


def build(source: Mapping, min_severity: Optional[str] = None) -> Dict[str, Any]:
    """Arma el modelo estructurado del informe a partir de los datos estructurados."""
    source = source if isinstance(source, Mapping) else {}
    coverage = _coverage(source)
    vulnerabilities, shown_ids = _vulnerabilities(source.get("matches"), min_severity)
    review = _review(source.get("review"))
    repository_raw = source.get("repository")
    if isinstance(repository_raw, Mapping):
        repository_name = str(repository_raw.get("name", "") or "")
        branch = str(repository_raw.get("branch", "") or "")
        commit = str(repository_raw.get("commit", "") or "")
        address = str(repository_raw.get("address", repository_name) or repository_name)
    else:
        address = str(repository_raw or "")
        repository_name = _display_repo(address)
        branch = str(source.get("branch", "") or "")
        commit = str(source.get("commit", "") or "")
    decision = _decision(source, vulnerabilities, coverage, review)
    model = {
        "schema_version": 1,
        "repository": {"name": repository_name, "branch": branch, "commit": commit},
        "decision": decision,
        "vulnerabilities": vulnerabilities,
        "review": review,
        "coverage": coverage,
        "filter": {"min_severity": min_severity if min_severity in ("critical", "high", "medium", "low") else None,
                   "shown_unique_ids": shown_ids},
        "domain_context": _domain_context(source.get("domain_context")),
    }
    for extra in ("id", "checked", "text", "package_code", "address", "missing", "unchecked", "phases",
                  "installed", "findings", "notes"):
        if extra in source:
            model[extra] = source[extra]
    model["decision"]["summary"] = decision_summary(model)
    return model


def decision_summary(model: Mapping) -> str:
    vuln = model["vulnerabilities"]
    counts = vuln["severity_counts"]
    cov = model["coverage"]
    pieces = []
    if counts["critical"]:
        pieces.append(f"OSV reportó {_plural(counts['critical'], 'aviso crítico', 'avisos críticos')}.")
    elif counts["high"]:
        pieces.append(f"OSV reportó {_plural(counts['high'], 'aviso de gravedad alta', 'avisos de gravedad alta')}.")
    elif counts["medium"]:
        pieces.append(f"OSV reportó {_plural(counts['medium'], 'aviso de gravedad media', 'avisos de gravedad media')}.")
    elif counts["low"]:
        pieces.append(f"OSV reportó {_plural(counts['low'], 'aviso de gravedad baja', 'avisos de gravedad baja')}.")
    install = cov["installation"]
    if install.get("status") == "error":
        reason = install.get("reason", "")
        if reason == "network_unavailable":
            pieces.append("La instalación quedó bloqueada por falta de acceso a Internet.")
        elif reason == "timeout":
            pieces.append("La instalación quedó bloqueada porque se agotó el tiempo.")
        elif reason == "budget":
            pieces.append("La instalación quedó bloqueada porque se agotó el límite de datos.")
        elif reason == "cancelled":
            pieces.append("La instalación no se hizo porque se canceló el análisis.")
        else:
            pieces.append("La instalación quedó bloqueada.")
        pieces.append("Los scripts de instalación siguen sin evaluar.")
    elif install.get("status") in ("partial", "incomplete"):
        pieces.append("La instalación no terminó.")
    if cov["osv"]["flagged_malicious"]:
        pieces.append(f"OSV marcó {_plural(cov['osv']['flagged_malicious'], 'paquete', 'paquetes')} como malicioso.")
    if cov["network_capture"].get("status") == "partial" and not pieces:
        pieces.append("El registro del tráfico del sandbox quedó incompleto.")
    if not pieces:
        if model["decision"]["recommendation"] == "nothing":
            pieces.append("No se encontraron indicios sospechosos en lo que se revisó.")
        elif model["decision"]["recommendation"] == "no":
            pieces.append("Se encontró al menos una alerta que conviene revisar antes de clonarlo.")
        else:
            pieces.append("Hay comprobaciones pendientes o avisos que conviene revisar.")
    return " ".join(pieces)


def _repo_header(model: Mapping, width: int) -> List[str]:
    repo = model["repository"]
    name = repo.get("name") or ""
    branch = repo.get("branch") or ""
    commit = str(repo.get("commit") or "")
    short = commit[:12]
    partial = model["decision"].get("analysis") == "partial"
    label = "ANÁLISIS PARCIAL" if partial else "ANÁLISIS COMPLETO"
    left = f"main @ {short}" if branch == "main" else (f"{branch} @ {short}" if branch else short)
    level = "  " + label
    space = max(1, width - _wide(left) - _wide(level))
    right = " " * space + level
    lines = [f"mac-code-guard  ·  {name}", left + right if short or branch else right,
             "─" * max(10, width - _wide("│ "))]
    return lines


def _coverage_rows(cov: Mapping) -> List[Tuple[str, str, str]]:
    rows = []
    osv = cov["osv"]
    if osv["status"] == "complete":
        rows.append(("[OK]", "Consulta OSV", f"{osv['completed']}/{osv['total']}  {_percent(osv['completed'], osv['total'])}   {osv['flagged_malicious']} maliciosos según OSV"))
    elif osv["status"] == "partial":
        rows.append(("[PARCIAL]", "Consulta OSV", f"{osv['completed']}/{osv['total']}  {_percent(osv['completed'], osv['total'])}   {osv['total'] - osv['completed']} pendientes"))
    elif osv["status"] == "not_applicable":
        rows.append(("[NO APLICA]", "Consulta OSV", f"{osv['completed']}/{osv['total']}"))
    else:
        rows.append(("[SIN DATOS]", "Consulta OSV", ""))
    pub = cov["publication"]
    if pub["status"] == "complete":
        rows.append(("[OK]", "Fechas de publicación", f"{pub['completed']}/{pub['total']}  {_percent(pub['completed'], pub['total'])}"))
    elif pub["status"] == "partial":
        rows.append(("[PARCIAL]", "Fechas de publicación", f"{pub['completed']}/{pub['total']}  {_percent(pub['completed'], pub['total'])}   {pub['total'] - pub['completed']} pendientes"))
    elif pub["status"] == "not_applicable":
        rows.append(("[NO APLICA]", "Fechas de publicación", f"{pub['completed']}/{pub['total']}"))
    elif pub["status"] == "omitted":
        rows.append(("[OMITIDA]", "Fechas de publicación", "No se pidió"))
    else:
        rows.append(("[SIN DATOS]", "Fechas de publicación", ""))
    dom = cov["domain_scan"]
    if dom["status"] == "complete":
        rows.append(("[OK]", "Búsqueda de dominios", f"{dom['completed']}/{dom['total']}  {_percent(dom['completed'], dom['total'])}"))
    elif dom["status"] == "partial":
        rows.append(("[PARCIAL]", "Búsqueda de dominios", f"{dom['completed']}/{dom['total']}  {_percent(dom['completed'], dom['total'])}   {dom['total'] - dom['completed']} incompletos"))
    elif dom["status"] == "omitted":
        rows.append(("[OMITIDA]", "Búsqueda de dominios", "No se pidió"))
    elif dom["status"] == "not_applicable":
        rows.append(("[NO APLICA]", "Búsqueda de dominios", f"{dom['completed']}/{dom['total']}"))
    else:
        rows.append(("[SIN DATOS]", "Búsqueda de dominios", ""))
    install = cov["installation"]
    status = install.get("status")
    reason = install.get("reason", "")
    if status == "complete":
        rows.append(("[OK]", "Instalación aislada", "Completa"))
    elif status == "error":
        reason_text = {"network_unavailable": "Sin acceso a Internet", "timeout": "Se agotó el tiempo",
                       "budget": "Límite de datos", "cancelled": "Se canceló el análisis"}.get(reason, "No se pudo instalar")
        rows.append(("[ERROR]", "Instalación aislada", reason_text))
    elif status == "partial":
        rows.append(("[PARCIAL]", "Instalación aislada", "La instalación no terminó"))
    elif status == "omitted":
        rows.append(("[OMITIDA]", "Instalación aislada", "No se pidió instalar las dependencias"))
    elif status == "unavailable":
        rows.append(("[NO DISPONIBLE]", "Instalación aislada", "Este motor solo lee el repositorio"))
    elif status == "not_authorized":
        rows.append(("[NO SE INSTALÓ]", "Instalación aislada", "Faltó la lectura o los paquetes"))
    elif status == "not_applicable":
        rows.append(("[NO APLICA]", "Instalación aislada", "No hay dependencias que instalar"))
    else:
        rows.append(("[SIN DATOS]", "Instalación aislada", ""))
    traffic = cov["network_capture"]
    if traffic.get("status") == "partial":
        rows.append(("[PARCIAL]", "Captura de tráfico", "Registro incompleto"))
    elif traffic.get("status") == "complete":
        rows.append(("[OK]", "Captura de tráfico", "Completa"))
    return rows


def _abbreviate_packages(packages: Sequence[Mapping]) -> str:
    names = []
    versions = []
    seen = set()
    for one in packages:
        if not isinstance(one, Mapping):
            continue
        name = str(one.get("name", "") or "")
        version = str(one.get("version", "") or "")
        if not name or (name, version) in seen:
            continue
        seen.add((name, version))
        names.append(name)
        versions.append(version)
    if not names:
        return ""
    if len(set(versions)) == 1 and len(names) > 1:
        prefix = names[0]
        for name in names[1:]:
            while prefix and not name.startswith(prefix):
                prefix = prefix[:-1]
        cut = max(prefix.rfind("-"), prefix.rfind("/"))
        if cut > 0:
            prefix = prefix[:cut + 1]
        if len(prefix) >= 3 and all(name.startswith(prefix) for name in names):
            return f"{prefix}*@{versions[0]}"
    return ", ".join(f"{name}@{version}" if version else name for name, version in zip(names, versions))


def _review_lines(group: Mapping, width: int, evidence_limit: int = 5) -> List[str]:
    rule = str(group.get("rule", "") or "")
    lines = []
    if rule == "listed_domains":
        references = [one for one in group.get("references", []) if isinstance(one, Mapping)]
        hosts = len(references)
        packages = []
        for ref in references:
            for one in ref.get("packages", []) or []:
                if isinstance(one, Mapping) and one not in packages:
                    packages.append(one)
        title = f"Dominios en listas de riesgo · {_plural(hosts, 'host', 'hosts')} en {_plural(len(packages), 'paquete', 'paquetes')}"
        lines.append(title)
        shown = references[:evidence_limit]
        if shown:
            first_packages = []
            for ref in shown:
                for one in ref.get("packages", []) or []:
                    if isinstance(one, Mapping) and one not in first_packages:
                        first_packages.append(one)
            abbreviated = _abbreviate_packages(first_packages)
            if abbreviated:
                lines.append("│ " + abbreviated)
            hosts_text = ", ".join(str(ref.get("host_display", "") or "") for ref in shown)
            lines.append("│ " + hosts_text)
            if len(references) > len(shown):
                lines.append(f"│ … y {len(references) - len(shown)} hosts más")
        lines.extend(_sentences("Referencias en el código. No se confirmaron conexiones."))
        return lines
    if rule == "git_hooks":
        files = [one for one in group.get("files", []) if isinstance(one, Mapping)]
        related = group.get("related_script") if isinstance(group.get("related_script"), Mapping) else None
        extra = " y un script relacionado" if related else ""
        lines.append(f"Hooks de Git · {_plural(len(files), 'archivo', 'archivos')}{extra}")
        for one in files[:evidence_limit]:
            path = str(one.get("path", "") or "")
            line = one.get("line")
            where = f"{path}:{line}" if line else path
            command = str(one.get("command", "") or "")
            lines.append("│ " + where + (f"    {command}" if command else ""))
        if len(files) > evidence_limit:
            lines.append(f"│ … y {len(files) - evidence_limit} archivos más")
        if related:
            path = str(related.get("path", "") or "")
            line = related.get("line")
            where = f"{path}:{line}" if line else path
            prepare = related.get("prepare", "")
            lines.append("│ " + where + (f'    "prepare": "{prepare}"' if prepare else ""))
        lines.append("Revisa los hooks antes de activarlos.")
        return lines
    if rule == "recent_versions":
        packages = [one for one in group.get("packages", []) if isinstance(one, Mapping)]
        age = group.get("age_days_lt", 7)
        lines.append(f"Versiones recientes · {_plural(len(packages), 'publicación', 'publicaciones')} con menos de {age} días")
        by_day: Dict[str, List[str]] = {}
        for one in packages:
            day = str(one.get("published", "") or "")
            label = f"{one.get('name', '')}@{one.get('version', '')}"
            by_day.setdefault(day, []).append(label)
        count = 0
        first_day = True
        for day in sorted(by_day, reverse=True):
            names = sorted(by_day[day], key=lambda text: text.lower())
            for index, name in enumerate(names):
                if count >= evidence_limit:
                    break
                prefix = f"│ {day}  " if first_day and index == 0 else ("│             " if index else f"│ {day}  ")
                lines.append(prefix + name)
                count += 1
            if count >= evidence_limit:
                break
            first_day = False
        if len(packages) > count:
            lines.append(f"│ … y {len(packages) - count} publicaciones más")
        return lines
    title = str(group.get("title", "") or group.get("label", "") or rule or "Indicador")
    items = group.get("items") if isinstance(group.get("items"), list) else group.get("evidence")
    if not isinstance(items, list):
        items = []
    lines.append(title)
    for item in items[:evidence_limit]:
        if isinstance(item, Mapping):
            text = str(item.get("text", item.get("where", "")) or "")
            where = str(item.get("where", "") or "")
            if where and text and where != text:
                text = f"{where}  {text}"
        else:
            text = str(item)
        if text:
            lines.append("│ " + _clean(text, 300))
    if len(items) > evidence_limit:
        lines.append(f"│ … y {len(items) - evidence_limit} más")
    note = str(group.get("note", group.get("action", "")) or "")
    lines.extend(_sentences(note))
    return lines


def _paint(text: str, code: str, colors: bool) -> str:
    return f"\033[{code}m{text}\033[0m" if colors else text


_TONES = {"critical": "31;1", "high": "33;1", "medium": "36", "low": "37", "unknown": "39"}


def _severity_table(vuln: Mapping, width: int, colors: bool) -> List[str]:
    counts = vuln["severity_counts"]
    cells = [(name, f"{SEVERITY_LABEL[name]} {counts[name]}") for name in SEVERITIES if counts[name]]
    if not cells:
        return []
    size = max(14, max(_wide(text) for _, text in cells) + 2)
    if (size + 1) * len(cells) + 1 > width:
        return ["  " + _paint(text, _TONES[name], colors) for name, text in cells]
    bars = ["─" * size] * len(cells)
    values = [text.center(size).replace(text, _paint(text, _TONES[name], colors)) for name, text in cells]
    return ["┌" + "┬".join(bars) + "┐", "│" + "│".join(values) + "│", "└" + "┴".join(bars) + "┘"]


def _coverage_table(rows: Sequence[Tuple[str, str, str]], width: int, colors: bool) -> List[str]:
    col = max([8] + [_wide(status) for status, _, _ in rows])
    offset = 25 + col + 2
    compact = width < offset + 20
    header = f"{'Comprobación':25}Estado" if compact else f"{'Comprobación':25}{'Estado':<{col}}  Detalle"
    lines = [_paint(header, "36;1", colors), "─" * width]
    for status, name, detail in rows:
        tone = {"[OK]": "32", "[ERROR]": "31;1", "[OMITIDA]": "39", "[NO APLICA]": "39"}.get(status, "33")
        left = f"{name:<25}" + _paint(status, tone, colors)
        if compact or not detail:
            lines.append(left)
            lines.extend(_wrap(detail, width, "  ", "  "))
        else:
            pieces = _wrap(detail, width - offset)
            lines.append(left + " " * (col - len(status) + 2) + pieces[0])
            lines.extend(" " * offset + piece for piece in pieces[1:])
    return lines


def _vulnerability_top_lines(vuln: Mapping, width: int, colors: bool, stored_v1: bool) -> List[str]:
    packages = vuln["packages"]
    all_advisories = []
    for package in packages:
        for advisory in package["advisories"]:
            all_advisories.append((package, advisory))
    if not all_advisories:
        return []
    critical = [one for one in all_advisories if one[1]["severity"] == "critical"]
    chosen = critical[:3] if critical else all_advisories[:3]
    compact = width < 72
    header = "  Paquete / Aviso" if compact else f"  {'Paquete':<30} {'Aviso':<22} Gravedad"
    lines = [] if stored_v1 else [_paint(header, "36;1", colors), "─" * width]
    for package, advisory in chosen:
        severity = advisory["severity"]
        versions = ", ".join(advisory["versions"]) or ""
        label = f"{package['name']}@{versions}" if versions else package["name"]
        ident = advisory["id"] or "Sin identificador"
        badge = _paint(SEVERITY_BADGE[severity], _TONES[severity], colors)
        if stored_v1:
            short = label[:30] + "…" if len(label) > 33 else label
            lines.append(f"  [{badge}] {short:<33} {ident}")
        elif compact or _wide(label) > 30 or _wide(ident) > 22:
            lines.extend(_wrap(label, width, "│ ", "│ "))
            lines.extend(_wrap(ident, width, "│ ", "│ "))
            lines.append("  " + badge)
        else:
            lines.append("│ " + label + " " * (31 - _wide(label)) + ident + " " * (23 - _wide(ident)) + badge)
        for title in advisory["title"].splitlines()[:1]:
            if title:
                prefix = "            │ " if stored_v1 else "│   "
                lines.extend(_wrap(_clean(title, 400), width, prefix, prefix))
    if critical:
        lines.append("  Verifica si se cumplen estas condiciones en tu entorno.")
    omitted = len(all_advisories) - len(chosen)
    if stored_v1 and omitted:
        lines.append(f"  … y {_plural(omitted, 'aviso', 'avisos')} más; usa --full para verlos todos.")
    elif omitted:
        lines.extend(_wrap("Usa --full para ver todos los avisos por paquete.", width, "  ", "  "))
    return lines


def _severity_line(vuln: Mapping) -> str:
    counts = vuln["severity_counts"]
    pieces = []
    for name in ("critical", "high", "medium", "low", "unknown"):
        if counts.get(name):
            pieces.append(f"{SEVERITY_LABEL[name]} {counts[name]}")
    return "  ".join(pieces)


def _package_table(vuln: Mapping, width: int, stored_v1: bool = False) -> List[str]:
    packages = vuln["packages"]
    if not packages:
        return []
    lines = ["PAQUETES CON AVISOS · OSV"]
    compact = not stored_v1 and width < 66
    if not compact:
        lines.append("Paquete y versión                Crít.  Alta  Media  Baja  Total")
    for package in packages:
        counts = package["severity_counts"]
        label = f"{package['name']}@{','.join(package['versions'])}"
        if compact:
            lines.extend(_wrap(label, width, "│ ", "│ "))
            lines.extend(_wrap(f"{_severity_line(package)} · Total {sum(counts.values())}", width, "  ", "  "))
            continue
        if stored_v1 and len(label) > 32:
            label = label[:29] + "…"
        elif not stored_v1:
            if _wide(label) > 30:
                lines.extend(_wrap(label, width, "│ ", "│ "))
                label = ""
            else:
                label = "│ " + label
        lines.append(f"{label:<32} {counts['critical']:>5} {counts['high']:>5} {counts['medium']:>6} {counts['low']:>5} {sum(counts.values()):>6}")
    counts = vuln["severity_counts"]
    if compact:
        lines.extend(["─" * width, f"IDENTIFICADORES ÚNICOS · {sum(counts.values())}"])
        lines.extend(_wrap(_severity_line(vuln), width, "  ", "  "))
        return lines
    lines.append("────────────────────────────────────────────────────────────────")
    lines.append(f"IDENTIFICADORES ÚNICOS          {counts['critical']:>5} {counts['high']:>5} {counts['medium']:>6} {counts['low']:>5} {sum(counts.values()):>6}")
    return lines


def _full_packages(vuln: Mapping, width: int) -> List[str]:
    lines = []
    for package in vuln["packages"]:
        lines.append(f"{package['name']} · {_plural(len(package['advisories']), 'aviso único', 'avisos únicos')} · {_plural(len(package['versions']), 'versión afectada', 'versiones afectadas')}")
        for advisory in package["advisories"]:
            title = advisory["title"]
            badge = SEVERITY_BADGE.get(advisory["severity"], "AVISO")
            ident = advisory["id"] or "Sin identificador"
            date = advisory["date"]
            lines.append(f"  [{badge}] {ident} · {date}" if date else f"  [{badge}] {ident}")
            versions = ", ".join(advisory["versions"])
            if versions:
                lines.append(f"          │ Versiones  {versions}")
            if title:
                for row in _wrap(_clean(title, 2000), width, "          │ ", "          │ "):
                    lines.append(row)
            if advisory["url"]:
                lines.append("          " + advisory["url"])
    return lines


def render(model: Mapping, mode: str = "summary", width: int = 80, colors: bool = False, icons: bool = True,
           total_missing: Optional[Sequence[str]] = None, *, stored_v1: bool = False) -> str:
    """El campo text del historial y JSON v1 conserva el formato anterior, sin estilos de Terminal."""
    colors = colors and not stored_v1
    width = min(max(40, width), 120)
    parts: List[str] = []
    header = _repo_header(model, width)
    parts.append("\n".join(header))
    conclusion = model["decision"]["recommendation"]
    summary = decision_summary(model)
    title = CONCLUSION_TITLE.get(conclusion, CONCLUSION_TITLE["review"])
    color = {"no": "31;1", "review": "33;1", "nothing": "32"}.get(conclusion, "33")
    title = _paint(title, color, colors)
    parts.append("\n".join([title, *tuple(_wrap(summary, width, "  ", "  "))]))
    if mode == "quiet":
        vuln = model["vulnerabilities"]
        lines = [f"Vulnerabilidades: {vuln['unique_ids']} avisos únicos en {vuln['package_names']} paquetes; "
                 f"{vuln['version_matches']} coincidencias en {vuln['package_versions']} versiones",
                 _severity_line(vuln)]
        lines.append(f"Indicadores: {model['review']['warnings']} avisos en {len(model['review']['groups'])} categorías")
        for status, name, detail in _coverage_rows(model["coverage"]):
            lines.append(f"{status:<11} {name:<24} {detail}".rstrip())
        return "\n".join(part for part in [*parts, *lines] if part)
    vuln = model["vulnerabilities"]
    if vuln["unique_ids"] or vuln["version_matches"]:
        lines = [
            _paint("VULNERABILIDADES · OSV", "36;1", colors),
            f"  {_plural(vuln['unique_ids'], 'aviso único', 'avisos únicos')} en {_plural(vuln['package_names'], 'paquete', 'paquetes')} · "
            f"{_plural(vuln['version_matches'], 'coincidencia', 'coincidencias')} en {_plural(vuln['package_versions'], 'versión', 'versiones')}",
            *(["  " + _severity_line(vuln)] if stored_v1 else _severity_table(vuln, width, colors)),
        ]
        minimum = model["filter"].get("min_severity")
        if minimum:
            lines.append(f"  Mostrando {model['filter']['shown_unique_ids']} de {_plural(vuln['unique_ids'], 'aviso único', 'avisos únicos')} "
                         f"con gravedad {SEVERITY_LABEL.get(minimum, minimum).lower()} o más.")
        lines.extend(_vulnerability_top_lines(vuln, width, colors, stored_v1))
        if mode in ("verbose", "full"):
            lines.append("")
            if mode == "verbose":
                lines.extend(_package_table(vuln, width, stored_v1))
            else:
                lines.extend(_full_packages(vuln, width))
        if vuln["severity_counts"].get("unknown"):
            lines.append(f"  {_plural(vuln['severity_counts']['unknown'], 'aviso sin clasificar', 'avisos sin clasificar')}.")
        parts.append("\n".join(lines))
    review = model["review"]
    if review["groups"]:
        limit = 5 if mode != "full" else 100000
        lines = [_paint("INDICADORES PARA REVISIÓN", "36;1", colors) +
                 f" · {_plural(review['warnings'], 'aviso', 'avisos')} en {_plural(len(review['groups']), 'categoría', 'categorías')}"]
        for group in review["groups"]:
            group_lines = _review_lines(group, width, evidence_limit=limit)
            if group_lines:
                lines.append("")
                if stored_v1:
                    lines.append("  [AVISO] " + group_lines[0])
                    lines.extend("          " + row for row in group_lines[1:])
                    continue
                lines.append(_paint("[AVISO]", "33;1", colors) + " " + group_lines[0])
                for row in group_lines[1:]:
                    if _wide(row) + 2 <= width:
                        lines.append("  " + row)
                    elif row.startswith("│ "):
                        lines.extend(_wrap(row[2:], width, "  │ ", "  │ "))
                    else:
                        lines.extend(_wrap(row, width, "  ", "  "))
        parts.append("\n".join(lines))
    rows = _coverage_rows(model["coverage"])
    notes_in = model.get("notes") if isinstance(model.get("notes"), Mapping) else {}
    pending = [str(one) for one in notes_in.get("missing", []) if isinstance(one, str)]
    pending = [one for one in pending if not one.startswith((
        "Versiones directas sin fecha de publicación comprobada",
        "Paquetes en los que no se pudieron buscar dominios en todo el código",
        "No se terminó de revisar los paquetes."))]
    unchecked = [str(one) for one in notes_in.get("unchecked", []) if isinstance(one, str)]
    if rows or (pending and mode != "quiet"):
        lines = [_paint("COBERTURA", "36;1", colors)]
        if stored_v1:
            lines.extend(f"  {status:<11} {name:<24} {detail}".rstrip() for status, name, detail in rows)
        else:
            lines.extend(_coverage_table(rows, width, colors))
        for one in pending:
            lines.extend(_wrap(one, width, "  ? ", "    "))
        if mode in ("verbose", "full"):
            for one in unchecked:
                lines.extend(_wrap(one, width, "  ? ", "    "))
        parts.append("\n".join(lines))
    notes = []
    if model["coverage"]["installation"].get("status") not in ("complete", "omitted", "not_applicable"):
        notes.append(NOT_INSTALLED)
    notes.extend(DATA_NOTES if review["groups"] or (not stored_v1 and vuln["packages"]) else (LAST,))
    parts.append("\n".join(line for one in notes for line in _wrap(one, width)))
    return "\n\n".join(part for part in parts if part)


def render_summary(model: Mapping, width: int = 80, colors: bool = False, icons: bool = True) -> str:
    return render(model, "summary", width, colors, icons)


def render_verbose(model: Mapping, width: int = 80, colors: bool = False, icons: bool = True) -> str:
    return render(model, "verbose", width, colors, icons)


def render_full(model: Mapping, width: int = 80, colors: bool = False, icons: bool = True) -> str:
    return render(model, "full", width, colors, icons)


def render_quiet(model: Mapping, width: int = 80, colors: bool = False, icons: bool = True) -> str:
    return render(model, "quiet", width, colors, icons)


def _review_from_findings(found: Sequence[Any]) -> List[Dict[str, Any]]:
    """Arma los grupos de revisión desde los hallazgos estructurados del motor."""
    listed: List[Dict[str, Any]] = []
    listed_entries: Dict[str, Dict[str, Any]] = {}
    hooks: Optional[Dict[str, Any]] = None
    recent: List[Dict[str, Any]] = []
    others: List[Dict[str, Any]] = []
    related: Optional[Dict[str, Any]] = None

    def packages_of(*texts: Any) -> List[Dict[str, str]]:
        found_packages = []
        for text in texts:
            for match in re.findall(r"«([^»]+)»", str(text or "")):
                name, _, version = match.rpartition(" ")
                if name and version and all(one["name"] != name or one["version"] != version for one in found_packages):
                    found_packages.append({"name": name, "version": version})
        return found_packages

    def paths_of(text: Any) -> List[str]:
        return [re.sub(r", línea \d+$", "", part.strip()) for part in re.split(r",\s*|\s+y\s+", str(text or "")) if part.strip()]

    for one in found:
        level = _get(one, "level")
        code = str(_get(one, "code") or "")
        if level != "aviso":
            if code == "autorun_usual":
                place = str(_get(one, "place") or "")
                path, _, rest = place.partition(", línea ")
                fragment = str(_get(one, "fragment") or "").strip().rstrip(",")
                prepare = ""
                match = re.match(r'"prepare"\s*:\s*"(.*)"', fragment)
                if match:
                    prepare = match.group(1)
                related = {"path": path, "line": int(rest) if rest.isdigit() else 0, "prepare": prepare}
            continue
        if code == "domain_listed":
            host = str(_get(one, "what") or "")
            if host not in listed_entries:
                entry = {"host_display": host, "packages": []}
                listed_entries[host] = entry
                listed.append(entry)
            for package in packages_of(_get(one, "place"), _get(one, "also")):
                if package not in listed_entries[host]["packages"]:
                    listed_entries[host]["packages"].append(package)
        elif code == "autorun":
            paths = paths_of(_get(one, "place")) + paths_of(_get(one, "also"))
            if any(path.startswith(".husky/") or "/.git/hooks/" in path or path.startswith(".git/hooks/") for path in paths):
                files = []
                place = str(_get(one, "place") or "")
                path, _, rest = place.partition(", línea ")
                files.append({"path": path, "line": int(rest) if rest.isdigit() else 0,
                              "command": str(_get(one, "fragment") or "")})
                for extra in paths_of(_get(one, "also")):
                    if extra != path:
                        files.append({"path": extra, "line": 0})
                hooks = {"rule": "git_hooks", "files": files}
            else:
                others.append({"rule": code, "title": str(_get(one, "title") or code),
                               "count": 1, "items": [{"where": str(_get(one, "place") or ""),
                                                       "text": str(_get(one, "fragment") or _get(one, "what") or "")}],
                               "note": str(_get(one, "detail") or "")})
        elif code == "package_new":
            label = str(_get(one, "what") or "")
            name, _, version = label.rpartition(" ")
            if name:
                recent.append({"name": name, "version": version,
                               "published": str(_get(one, "place") or "")})
        else:
            others.append({"rule": code, "title": str(_get(one, "title") or code), "count": 1,
                           "items": [{"where": str(_get(one, "place") or ""),
                                      "text": str(_get(one, "what") or _get(one, "fragment") or "")}],
                           "note": str(_get(one, "detail") or "")})
    groups = []
    if listed:
        groups.append({"rule": "listed_domains", "references": listed})
    if hooks:
        if related:
            hooks["related_script"] = related
        groups.append(hooks)
    if recent:
        groups.append({"rule": "recent_versions", "age_days_lt": 7, "packages": recent})
    groups.extend(others)
    return groups


def source_from_report(report: Any, conclusion: str, *, clone: str = "pending") -> Dict[str, Any]:
    """Traduce el `Report` del motor a los datos estructurados que usa el modelo."""
    detail = getattr(report, "coverage_detail", None)
    matches = []
    for one in getattr(report, "vulnerabilities", ()) or ():
        matches.append({"ecosystem": one.ecosystem, "package": one.package, "version": one.version,
                        "id": one.identifier, "severity": one.severity, "date": one.published,
                        "title": one.title, "url": one.link, "source": one.source, "malware": one.malware})
    malicious = len({(one["ecosystem"], one["package"], one["version"]) for one in matches if one["malware"]})
    if detail is None:
        checked, total = report.coverage
        coverage = {"osv": {"checked": checked, "total": total, "flagged_malicious": malicious},
                    "direct_version_dates": {"verified": 0, "total": 0},
                    "domain_scan": {"status": "omitted"},
                    "installation": "omitted", "network_capture": "complete"}
    else:
        coverage = {
            "osv": {"checked": report.coverage[0], "total": report.coverage[1], "flagged_malicious": malicious},
            "direct_version_dates": {"verified": detail.dates_checked, "total": detail.dates_total},
            "domain_scan": ({"status": "omitted"} if detail.code_omitted
                            else {"complete": detail.code_checked, "total": detail.code_total}),
            "installation": {"status": detail.install_status, **({"reason": detail.install_reason} if detail.install_reason else {})},
            "network_capture": "partial" if detail.traffic_incomplete else "complete",
        }
    try:
        from protocol import effective_missing
        missing = effective_missing(report)
    except Exception:
        missing = list(report.missing)
    return {
        "repository": report.address,
        "branch": report.branch,
        "commit": report.commit,
        "conclusion": conclusion,
        "analysis": "partial" if missing else "complete",
        "clone": clone,
        "coverage": coverage,
        "matches": matches,
        "review": _review_from_findings(report.found),
        "domain_context": {},
        "missing": list(report.missing),
        "unchecked": list(report.unchecked),
        "notes": {"missing": missing, "unchecked": list(report.unchecked)},
    }
