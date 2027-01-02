# A setter with `self: Own[Self]` takes its receiver, and a `Box` only lends the
# object it holds: the consuming method's refusal, naming the property.
# (A documented restriction: docs/LANGUAGE_FEATURES.md, Consuming Methods.)
from typing import Self
from tpy import int32, Own
from tplib.box import Box


class H:
    @property
    def p(self) -> int32:
        return 0

    @p.setter
    def p(self: Own[Self], v: int32) -> None:
        pass


def store(b: Box[H]) -> None:
    b.p = 1  # tpyc: error(/Cannot call consuming method 'p' through a Deref chain/)


store(Box(H()))
