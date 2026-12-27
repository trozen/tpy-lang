# A closure that takes an owned `@dynamic` object by value is refused with its
# line: the object has no copy. One that is only borrowed is a pointer, which
# copies (lambda_captures_optional_dynamic, dyn_local_aliases).
from typing import Callable, Protocol
from tpy import Own, dynamic, int32


@dynamic
class Shape(Protocol):
    def area(self) -> int32: ...


class Square(Shape):
    def area(self) -> int32:
        return 42


def make(d: Own[Shape]) -> Callable[[], int32]:
    return lambda: d.area()  # tpyc: error(/Lambda cannot capture 'd': it holds non-copyable type 'Shape' \(it is a @dynamic protocol\)/)


print(make(Square())())
