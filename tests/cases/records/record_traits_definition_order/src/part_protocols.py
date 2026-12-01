# A class implementing a protocol that extends a trait protocol (Copyable,
# Send, Sync, Default): conformance is checked once the traits are solved.
from typing import Protocol

from tpy import Copyable, Default, Send, Sync


class CanCopy(Copyable, Protocol): ...


class CanSend(Send, Protocol): ...


class CanSync(Sync, Protocol): ...


class CanDefault(Default, Protocol): ...


class ViaCopyable(CanCopy):  # tpyc: ok
    x: int

    def __init__(self) -> None:
        self.x = 1


class ViaSend(CanSend):  # tpyc: ok
    x: int

    def __init__(self) -> None:
        self.x = 2


class ViaSync(CanSync):  # tpyc: ok
    x: int

    def __init__(self) -> None:
        self.x = 3


class ViaDefault(CanDefault):  # tpyc: ok
    x: int

    def __init__(self) -> None:
        self.x = 4


def main() -> None:
    print("protocols:", ViaCopyable().x, ViaSend().x, ViaSync().x,
          ViaDefault().x)
