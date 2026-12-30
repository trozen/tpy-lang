from typing import Protocol, runtime_checkable


@runtime_checkable
class Item(Protocol):
    def right(self) -> int: ...
