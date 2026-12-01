# A field `M[Pin]` (`type M[T] = Send[T]`, @nomove `Pin`) is not movable: no move return
# (LANGUAGE_FEATURES.md "Movability trait + `@nomove`").
from tpy import Own, Send, int32, nomove

type M[T] = Send[T]


@nomove
class Pin:
    n: int32

    def __init__(self) -> None:
        self.n = 1


class Holder:
    pin: M[Pin]

    def __init__(self) -> None:
        self.pin = Pin()

    def __del__(self) -> None:
        pass


def build() -> Own[Holder]:
    h = Holder()
    return h  # tpyc: error(/cannot move into return type: Holder is not movable/)


build()
