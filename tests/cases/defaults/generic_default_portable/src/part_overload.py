# `typing.overload` sets of generics whose defaults fill type-parameter-typed
# parameters, at the shapes that run under CPython.
from typing import overload
from tpy import int32


# posonly: a later parameter's default ranks the call
@overload
def posonly[T](x: T, y: T | None = None, z: int32 = 5, /) -> T: ...
@overload
def posonly[T](x: T, y: T | None, z: str, /) -> T: ...
def posonly[T](x: T, y: T | None = None, z: int32 | str = 5, /) -> T:  # tpyc: ok
    print("posonly z", z)
    if y is None:
        return x
    return y


# class type parameter: the method copy's default is its own
class Bin[T]:
    @overload
    def take(self, x: int32, y: T | None = None) -> T | None: ...
    @overload
    def take(self, x: str, y: T | None = None) -> T | None: ...
    def take(self, x: int32 | str, y: T | None = None) -> T | None:  # tpyc: ok
        return y


def main() -> None:
    a = posonly(3)  # tpyc: ok
    b = posonly(3, 4)
    print("posonly", a, b)
    print("class", Bin[int32]().take(1), Bin[str]().take("a", "b"))  # tpyc: ok
