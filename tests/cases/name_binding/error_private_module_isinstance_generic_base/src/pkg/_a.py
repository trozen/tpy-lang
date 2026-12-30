from typing import Protocol, runtime_checkable


@runtime_checkable
class Src[T](Protocol):
    def get_a(self) -> T: ...
