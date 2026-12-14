# A `__next__` a class macro builds through `ast.function` carries the
# implicit `@error_return(StopIteration)` a written one does, so it raises
# StopIteration and drives a `for`.
from tpy import int32
from nextmac import add_next, add_next_declared
import part_declared
import part_protocol


# implicit: the macro passes no error_return
@add_next
class Counter:
    def __init__(self, n: int32, limit: int32) -> None:
        self.n = n
        self.limit = limit

    def __iter__(self) -> "Counter":
        return self


# explicit: the macro passes error_return="StopIteration"
@add_next_declared
class Declared:
    def __init__(self, n: int32, limit: int32) -> None:
        self.n = n
        self.limit = limit

    def __iter__(self) -> "Declared":
        return self


def main() -> None:
    for v in Counter(0, 3):  # tpyc: ok
        print("implicit", v)
    for v in Declared(0, 2):  # tpyc: ok
        print("explicit", v)
    part_declared.main()
    part_protocol.main()


main()
