# An integer type argument reaches a generic's members: a method's return
# and a class-pattern capture at N = 2 are `Array[int32, 2]`, aliasing the
# owner's field.
from tpy import Array, Own, int32


def read(tag: str, a: Array[int32, 2]) -> None:
    print("members:", tag, len(a), a[1])


class Base[T, N: int]:
    def __init__(self, items: Own[Array[T, N]]) -> None:
        self.items = items

    def get(self) -> Array[T, N]:
        return self.items


def write(a: Array[int32, 2], v: int32) -> None:
    a[0] = v


def filled() -> Own[Array[int32, 2]]:
    a = Array[int32, 2]()
    a[1] = 7
    return a


def main() -> None:
    read("base", Base[int32, 2](filled()).get())  # tpyc: ok
    b = Base[int32, 2](filled())
    match b:
        case Base(items=a):
            # The capture is the owner's Array[int32, 2]: a write shows.
            write(a, 3)  # tpyc: ok
            print("members: capture", b.items[0])
    # The method's result is the owner's array: a write through it shows.
    g = b.get()  # tpyc: ok
    g[0] = 4
    print("members: get", b.items[0])
