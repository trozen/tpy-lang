from typing import Protocol, runtime_checkable


@runtime_checkable
class Item(Protocol):
    def left(self) -> int: ...
