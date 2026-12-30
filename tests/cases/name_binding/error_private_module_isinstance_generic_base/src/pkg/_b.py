from typing import Protocol, runtime_checkable


@runtime_checkable
class Src[T](Protocol):
    def get_b(self) -> T: ...
