from typing import Protocol, runtime_checkable
from .._a import Held as HeldBase


class X:
    log: list[str]

    def __init__(self) -> None:
        self.log = ["deep"]


# A protocol of the same name as the one it extends.
@runtime_checkable
class Held[T](HeldBase[T], Protocol):
    def deep(self) -> T: ...
