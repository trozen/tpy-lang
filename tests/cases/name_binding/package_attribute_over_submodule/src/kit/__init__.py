from tpy import Own
from .sub import base
from .C import C
from .Fault import suffix


def sub() -> str:
    return base() + "+own"


def twice(c: C) -> None:
    c.n = c.n * 2


class Fault(Exception):
    def __init__(self, text: str) -> None:
        super().__init__(text)
        self.text = text

    def again(self) -> 'Own[Fault]':
        return Fault(self.text + suffix())
