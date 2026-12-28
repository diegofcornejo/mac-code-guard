"""Lo que se le pide a la persona, según lo que salió. Lo que dice cada hallazgo se arma con estas frases.

Quien lee un aviso está frente a la Mac, y es quien actúa: ninguna le pide que le avise a otra persona. Las de zsh están en
common.zsh, con los mismos nombres, y dicen lo mismo.
"""

ALERT_STEPS = (
    "desconecta la Mac de internet, no escribas contraseñas en ella y no borres nada. "
    "Desde otro equipo, cambia tus contraseñas y cierra tus sesiones."
)
ALERT_ACTION = f"Haz esto ahora: {ALERT_STEPS}"

_OR_ELSE = "Si no lo logras, trátalo como una alerta."
FIND_OUT = f"averigua de dónde salió. {_OR_ELSE}"  # algo que la persona no reconoce
KEEP_AND_FIND_OUT = f"no lo borres: {FIND_OUT}"
WHO_DID_IT = f"averigua qué programa lo hizo. {_OR_ELSE}"  # algo que ella no cambió

# Con lo que empieza una alerta que puede ser de la persona. Si la marca como revisada, ya no detiene la instalación: cada
# alerta que empiece así está anotada en tests/test_docs.zsh.
IF_YOU_DID_IT = "Si lo hiciste tú"
IF_YOU_PUT_IT = "Si lo pusiste tú"
CAN_BE_YOURS = (IF_YOU_DID_IT, IF_YOU_PUT_IT)
# Va después de cualquiera de los dos: a la víctima de un engaño también le consta que lo hizo ella.
NOT_ASKED = "y no te lo pidieron en una entrevista, una oferta de trabajo o una página web, márcalo como revisado."

FAILURE = "es una falla de mac-code-guard: cuéntala en su repositorio, sin contraseñas ni llaves."
IF_REPEATED = f"Si se repite, {FAILURE}"
