"""Operaciones locales de la VM. No reciben la dirección ni el transporte privado."""
from typing import Callable, NamedTuple, Protocol


class Policy(NamedTuple):
    # La descarga nunca crea un árbol de trabajo. Solo se extrae después de verificar.
    bare: bool = True
    depth: int = 1
    tags: bool = False
    hooks: bool = False
    external_filters: bool = False
    inherit_config: bool = False
    submodules: bool = False
    lfs: bool = False


class Omissions(NamedTuple):
    submodules: bool
    lfs: bool


class Guest(Protocol):
    def verify_commit(self, commit: str) -> str:
        """Comprobar la integridad del objeto, su tipo y el árbol completo sin salir a la red."""
        ...

    def checkout_detached(self, commit: str, policy: Policy) -> str:
        """En un árbol nuevo, sin remoto ni red. Devolver HEAD después de extraer."""
        ...

    def skipped(self) -> Omissions:
        """Detectar entradas gitlink del índice y punteros LFS, no solo .gitmodules."""
        ...


def materialize(guest: Guest, commit: str, check: Callable[[], None]) -> Omissions:
    check()
    if guest.verify_commit(commit) != commit:
        raise ValueError
    check()
    if guest.checkout_detached(commit, Policy()) != commit:
        raise ValueError
    check()
    skipped = guest.skipped()
    if type(skipped) is not Omissions or any(type(flag) is not bool for flag in skipped):
        raise ValueError
    return skipped
