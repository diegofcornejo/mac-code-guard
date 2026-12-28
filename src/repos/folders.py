"""En qué carpetas puede estar la Terminal: lo que cambian cd, pushd y popd.

No siempre se sabe si una orden corre, «false && popd», ni si vale después, «(popd)». Por eso se guardan todas las posibles, y
la primera es la normal.
"""
from typing import Callable, Dict, Iterable, NamedTuple, Optional, Tuple

MAX_PLACES = 16  # carpetas en las que puede estar al mismo tiempo
MAX_LEFT = 50  # las que quedan de un `pushd` adentro de otro
CONDITIONS = {"false", "[", "[[", "test", "((…))"}  # es normal que fallen


class Place(NamedTuple):
    folder: str = ""
    left: Tuple[str, ...] = ()  # las de antes de cada `pushd`
    before: str = ""  # la de `cd -`
    is_sure: bool = True  # si no, solo está ahí cuando falla algo que casi nunca falla: cd a && make && cd ..


Places = Tuple[Place, ...]


class Turn:
    """Un grupo de órdenes que se está leyendo, y la lista de «&&» y «||» en la que va."""
    __slots__ = ("entry", "first", "start", "ended", "failed", "sign", "is_done", "is_not", "last", "other", "ends")

    def __init__(self, now: Places) -> None:
        self.entry = self.first = self.start = now
        self.ended: Places = ()  # dónde queda si lo de antes del «&&» sale bien, y si no
        self.failed: Places = ()
        self.sign, self.is_done = "", False
        self.is_not = False  # ! ls
        self.last: Tuple[Places, Places] = (now, ())
        self.other: Places = ()  # lo que sigue si no se cumple un `if`
        self.ends: Places = ()  # dónde terminó cada una de sus partes


class Folders:
    def __init__(self) -> None:
        self.now: Places = (Place(),)
        self.failed: Optional[Places] = None  # dónde queda si la última orden falla. None si no la cambió
        self.kept: Places = ()  # dónde estaba al salir antes de un `for` o de una función
        self.movers: Dict[str, Places] = {}  # las funciones que la cambian, y dónde queda
        self.is_odd = self.is_lost = False

    def both(self, *groups: Iterable[Place]) -> Places:
        found: Dict[Tuple[str, Tuple[str, ...], str], Place] = {}
        for group in groups:
            for one in group:
                known = found.get(one[:3])
                if len(found) < MAX_PLACES or known:
                    found[one[:3]] = one if not known or one.is_sure else known
                else:
                    self.is_lost = True
        return tuple(found.values())

    # --- Lo que hace una orden ---

    def go(self, change: Callable[[Place], Iterable[Place]], can_fail: Optional[bool], is_here: bool) -> None:
        """La cambia. Si falla, porque esa carpeta no existe, sigue en la que estaba. `can_fail` es None si nunca falla, y False
        si es raro."""
        before = self.now
        self.now = self.both((new for one in before for new in change(one)), () if is_here else before)
        self.failed = () if can_fail is None else before if can_fail else tuple(one._replace(is_sure=False) for one in before)

    def call(self, name: str) -> None:
        """Corre una función que la cambia. Cuánto depende de lo que le den, y de dónde está."""
        if name in self.movers:
            self.now, self.is_lost = self.both(self.now, self.movers[name]), True

    def stop(self, is_all: bool) -> None:
        """exit, y también break o return, que solo salen de donde están."""
        self.kept = self.kept if is_all else self.both(self.kept, self.now)
        self.now = self.failed = ()

    # --- Las listas y los grupos ---

    def done(self, turn: Turn, program: str, name: str, is_piped: bool, was_piped: bool) -> None:
        """Terminó una orden, o se escribió la función `name`. `is_piped` si le pasa su resultado a otra, y `was_piped` si
        recibe el de otra."""
        ended, failed = self.now, self.failed
        if failed is None:
            failed = ended if program in CONDITIONS else tuple(one._replace(is_sure=False) for one in ended)
        self.failed = None
        if turn.is_not:
            ended, failed, turn.is_not = tuple(one._replace(is_sure=True) for one in failed), ended, False
        if name:  # escribirla no la corre
            ended, self.kept = self.both(ended, self.kept), ()
            if self.is_odd or not _is_same(ended, turn.start):
                self.movers[name] = ended
            ended, failed, self.is_odd = turn.start, (), False
        if is_piped:  # corre en otra Terminal
            self.now = turn.start
            return
        if was_piped:  # en zsh, la última corre en esta
            ended = failed = self.both(turn.start, ended)
        turn.ended = self.both(turn.ended, ended) if turn.sign == "||" else ended
        turn.failed = self.both(turn.failed, failed) if turn.sign == "&&" else failed
        self.now = self.both(turn.ended, turn.failed)
        turn.is_done = True

    def next(self, turn: Turn, sign: str) -> None:
        """Lo que separa una orden de la otra."""
        if not turn.is_done:  # la línea que sigue a un «&&»
            return
        turn.is_done = False
        if sign in ("&&", "||"):
            turn.sign = sign
            self.now = turn.start = (turn.ended if sign == "&&" else turn.failed) or turn.start
            return
        turn.last, turn.sign = (turn.ended, turn.failed), ""
        self._restart(turn, turn.first if sign[:1] == "&" else self.both(turn.ended, turn.failed) or turn.first)

    def _restart(self, turn: Turn, now: Places) -> None:
        self.now = turn.first = turn.start = now

    def word(self, turn: Turn, kind: str, text: str) -> None:
        """then, do, else, elif o «!»"""
        ended, failed = turn.last
        turn.is_not = turn.is_not or text == "!"
        if text == "then" and kind == "if" or text == "do" and kind == "while":
            turn.other = failed
            self._restart(turn, ended or turn.first)
        elif text in ("else", "elif") and kind == "if":
            turn.ends = self.both(turn.ends, self.now)
            self._restart(turn, turn.other or turn.entry)
            turn.other = ()

    def case(self, turn: Turn, sign: str) -> None:
        """Termina uno de los casos de un `case`, o empieza, sin `sign`. Con «;&» sigue en el otro."""
        if sign:
            turn.ends = self.both(turn.ends, self.now)
            turn.other = self.now if sign != ";;" else ()
        else:
            self._restart(turn, self.both(turn.entry, turn.other))

    def leave(self, turn: Turn, kind: str, is_apart: bool) -> None:
        """Termina el grupo. `is_apart` si corre en otra Terminal."""
        self.failed = None
        if is_apart:
            self.now, self.kept = turn.entry, ()
        elif kind == "if":
            self.now = self.both(self.now, turn.ends, turn.other) or turn.entry
        elif kind == "case":
            self.now = self.both(self.now, turn.ends, turn.entry)
        elif kind != "{":  # se repite, o no corre ni una vez
            is_far = self.now and self.now[0].folder[:1] in ("/", "~", "$")  # la otra vez va a la misma
            self.is_lost = self.is_lost or not is_far and not _is_same(self.now, turn.entry)
            self.now, self.kept = self.both(self.now, turn.other, self.kept, turn.entry), ()


def _is_same(some: Places, others: Places) -> bool:
    return not some or not others or some[0][:2] == others[0][:2]
