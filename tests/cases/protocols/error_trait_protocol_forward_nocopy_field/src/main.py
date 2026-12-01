# A class implementing a Copyable-extending protocol, nocopy only through a later field's
# class, is refused (LANGUAGE_FEATURES.md "Copyable Marker Protocol").
from typing import Protocol

from tpy import Copyable, Own, nocopy


class CanCopy(Copyable, Protocol): ...


@nocopy
class Res:
    def __init__(self, v: int) -> None:
        self.v = v


class Holder(CanCopy):  # tpyc: error(/declares implementation of protocol 'CanCopy' but does not satisfy/)
    def __init__(self, m: Own["Mid"]) -> None:
        self.m = m


class Mid:
    def __init__(self, r: Own[Res]) -> None:
        self.r = r


print(Holder(Mid(Res(1))).m.r.v)
