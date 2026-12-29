"""El contrato del motor: la máquina desechable que descarga, lee y observa la instalación.

La Mac habla con el motor a través de este contrato, nunca con las órdenes del motor. Cada adaptador
(Apple container o Colima en esta entrega) declara si permite instalar y demuestra el aislamiento
antes de que se descargue nada. Una máquina es de un solo análisis: se crea, se comprueba y se destruye entera.
"""
from typing import NamedTuple, Protocol

from checkout import Transport  # noqa: F401  (re-export: el único adaptador de confianza de descarga)
from image import Image
from protocol import Run
from proxy import Gateway


class Capabilities(NamedTuple):
    """Lo que el motor declara. Con `install` en False solo lee: la instalación se ofrece apagada."""
    install: bool


class Unusable(ValueError):
    """El motor no se puede usar: no está, es anterior a la mínima probada o le faltan recursos.

    Es parte del contrato: el coordinador la captura y muestra su motivo, en vez de tragarlo en un
    «el análisis no se completó» genérico. El texto es del guard, nunca datos del repositorio.
    """


class Machine(NamedTuple):
    """La máquina desechable de un análisis. `id` la identifica para acreditar su propiedad al retirarla."""
    id: str


class Proof(NamedTuple):
    """La comprobación de aislamiento, hecha desde dentro de la VM con un contenedor vacío."""
    isolated: bool


class Receipt(NamedTuple):
    """El resultado de destruir la máquina. False si no se pudo demostrar su retirada."""
    destroyed: bool


class Ownership(NamedTuple):
    """La prueba de propiedad de una máquina, acreditada por el adaptador antes de retirarla.

    `mine` es True solo si la identidad de la instancia y su espacio exclusivo son los del guard;
    un prefijo no basta. `identity` es la identidad confirmada por el adaptador.
    """
    mine: bool
    identity: str = ""


class Engine(Protocol):
    """Adaptador de confianza. Ningún otro código de la Mac toca el motor ni sus órdenes."""

    def probe(self) -> Capabilities:
        """Qué permite este motor, sin crear nada."""
        ...

    def create(self, run: Run, image: Image) -> Machine:
        """Crea una máquina nueva para este análisis, con la imagen verificada. Sin reutilizar otra."""
        ...

    def isolate(self, machine: Machine, gateway: Gateway) -> Proof:
        """Demuestra, dentro de la VM y antes de descargar, que solo sale por el proxy y no ve la Mac."""
        ...

    def transport(self, machine: Machine) -> Transport:
        """El canal de datos con la máquina ya comprobada. Exclusivo de este análisis."""
        ...

    def cancel(self, machine: Machine) -> None:
        """Detiene la máquina sin destruirla, al cancelar."""
        ...

    def destroy(self, machine: Machine) -> Receipt:
        """Borra la máquina entera, también si se canceló o falló."""
        ...

    def inspect(self, machine_id: str) -> Ownership:
        """Acredita si la máquina es de este guard, por identidad y espacio, antes de retirarla.

        Se usa al recuperar una interrupción: el identificador leído del diario no se da por bueno,
        y sin esta prueba la máquina no se retira.
        """
        ...
