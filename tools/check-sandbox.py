"""La decisión de entregar el sandbox, a partir de la matriz de aceptación.

La matriz reúne, con datos ficticios propios, lo que se comprobó del aislamiento y de cada fase:
lectura pública, transferencia privada simulada, OSV parcial, instalación solicitada y no solicitada,
trampas, atribución, limpieza y cancelación en cada fase. `evaluate` devuelve los motivos que impiden
entregar; una lista vacía significa aprobado. Solo se registran resultados, tiempos, máximos y
versiones: nunca datos personales ni contenido descargado.

Sin autorización explícita la herramienta no arranca ningún motor: `run_real` se niega si no llega
`authorized=True`, y las comprobaciones reales (pasos 4–5 del plan) quedan para la pausa obligatoria
con permiso explícito, documentadas en docs/desarrollo.md. No forman parte de las pruebas unitarias.
"""
from typing import List, NamedTuple, Sequence, Tuple

# El estado de cada comprobación.
STATE_OK = "ok"                    # se hizo, se midió y pasó
STATE_FAILED = "failed"            # se hizo y se midió, y falló
STATE_MISSING = "missing"          # falta la prueba
STATE_UNMEASURED = "unmeasured"    # no se pudo medir
STATE_SKIPPED = "skipped"          # se saltó el motor

# El veredicto de la decisión de entrega.
APPROVED = "aprobado"
PENDING = "pendiente"
REJECTED = "rechazo"

# Una salida fuera del proxy se describe solo con uno de estos destinos controlados, nunca un dominio
# ni una dirección real: así el motivo no repite un dato ajeno.
LEAK_KINDS = ("mac", "red-local", "vm", "dns", "udp", "ipv4", "ipv6")

# Los ejes de la matriz, en orden fijo: lo que pide el plan (§8 y los pasos 4–5).
CHECKS = (
    "aislamiento",               # solo se llega al proxy; la Mac y la red local no son alcanzables
    "lectura-publica",           # un repositorio público se lee entero
    "transferencia-privada",     # transferencia privada simulada, con consentimiento
    "osv-parcial",               # OSV responde parcial: lo no comprobado queda sin comprobar
    "instalacion-solicitada",    # se instala solo si se pidió y el motor lo permite
    "instalacion-no-solicitada",  # sin pedirla, no se instala nada
    "trampas",                   # leer una trampa es ALERTA
    "atribucion",                # el proceso que leyó la trampa es el que se conectó
    "limpieza",                  # no queda nada; el siguiente análisis retira los restos
    "cancelacion-fetch",         # cancelar en la descarga
    "cancelacion-read",          # cancelar en la lectura
    "cancelacion-packages",      # cancelar en los paquetes
    "cancelacion-install",       # cancelar en la instalación
)


class Check(NamedTuple):
    """Una comprobación de la matriz. `name` es uno de `CHECKS`; `state`, uno de los estados."""
    name: str
    state: str


class Evidence(NamedTuple):
    """La evidencia de una corrida de aceptación. Solo resultados, tiempos, máximos y versiones.

    `leaks` son las salidas fuera del proxy, cada una con su destino controlado de `LEAK_KINDS`.
    Una salida así es rechazo aunque el informe del repositorio haya salido bien: el informe no es
    parte de esta evidencia.
    """
    engine: str                  # el motor probado y su versión (ficticio en lo simulado)
    checks: Tuple[Check, ...]
    leaks: Tuple[str, ...] = ()
    max_memory_mb: int = 0       # el máximo de memoria observado
    seconds: float = 0.0         # el tiempo total de la corrida
    guard_version: str = ""      # la versión del guard probada


def _check_reasons(check: Check) -> List[str]:
    name, state = check.name, check.state
    if state == STATE_OK:
        return []
    if state == STATE_FAILED:
        return [f"rechazo: la comprobación «{name}» no pasó."]
    if state == STATE_MISSING:
        return [f"pendiente: falta la comprobación «{name}»."]
    if state == STATE_UNMEASURED:
        return [f"pendiente: no se pudo medir «{name}»."]
    if state == STATE_SKIPPED:
        return [f"pendiente: se saltó el motor en «{name}»."]
    return [f"pendiente: la comprobación «{name}» no tiene un resultado válido."]


def evaluate(evidence: Evidence) -> List[str]:
    """Los motivos que impiden entregar el sandbox. Una lista vacía = aprobado para entregar.

    Un rechazo gana sobre cualquier pendiente: si hay una salida fuera del proxy, se rechaza aunque
    todo lo demás haya salido bien. Una matriz vacía, o con una comprobación que no se reconoce o que
    se repite, queda pendiente: falta la prueba.
    """
    if not isinstance(evidence, Evidence):
        raise ValueError("La evidencia no es válida.")
    reasons: List[str] = []
    checks = evidence.checks
    if not checks:
        reasons.append("pendiente: falta la matriz de comprobaciones.")
    else:
        seen = set()
        for check in checks:
            name = check.name
            if name not in CHECKS:
                # Un nombre que la matriz no conoce no se aprueba ni se repite en el motivo.
                reasons.append("pendiente: la matriz trae una comprobación que no se reconoce.")
                continue
            if name in seen:
                reasons.append("pendiente: la matriz repite una comprobación.")
                continue
            seen.add(name)
            reasons.extend(_check_reasons(check))
    for kind in evidence.leaks:
        if kind in LEAK_KINDS:
            reasons.append(f"rechazo: hubo una salida fuera del proxy ({kind}).")
        else:
            reasons.append("rechazo: hubo una salida fuera del proxy.")
    return reasons


def verdict(reasons: Sequence[str]) -> str:
    """'aprobado' sin motivos; 'rechazo' si alguno es un rechazo; si no, 'pendiente'."""
    if not reasons:
        return APPROVED
    if any(reason.startswith("rechazo:") for reason in reasons):
        return REJECTED
    return PENDING


def sample_evidence() -> Evidence:
    """La matriz reproducible, toda verde, con datos ficticios propios.

    Cubre los ejes que pide el plan y es la plantilla para las comprobaciones reales (pasos 4–5):
    aquí solo hay resultados inventados, sin red, sin motores y sin datos de nadie. Para probar un
    caso, se cambia con `._replace(...)`.
    """
    return Evidence(
        engine="colima 0.10.3 (simulado)",
        checks=tuple(Check(name, STATE_OK) for name in CHECKS),
        leaks=(),
        max_memory_mb=512,
        seconds=37.0,
        guard_version="1.1.0",
    )


def run_real(engine=None, *, authorized: bool = False):
    """Las comprobaciones reales con un motor de verdad (pasos 4–5 del plan).

    Sin autorización explícita no arranca ningún motor ni hace red: se niega antes de tocar nada.
    Aun con autorización, las comprobaciones en sí quedan para la pausa obligatoria con permiso
    explícito, y están documentadas en docs/desarrollo.md. No forman parte de las pruebas unitarias.
    """
    if not authorized:
        raise RuntimeError("Sin autorización explícita no se arranca ningún motor.")
    raise NotImplementedError("Las comprobaciones reales esperan la pausa obligatoria con permiso explícito.")
