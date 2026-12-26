# Every generic is supplied by a star of a star.
from again import *

at_module = Array[int32, 3]([7, 8, 9])
empty_at_module: dict[str, int32] = dict[str, int32]()


def main() -> None:
    # Constructed empty, from a value, and beside an annotation.
    empty = Array[int32, 3]()
    empty[1] = 5
    print("star empty:", empty[0], empty[1], len(empty))
    print("star value:", len(Array[int32, 3]([1, 2, 3])), at_module[2])
    xs: list[int32] = list[int32]()
    xs.append(4)
    seen = set[int32]([1, 1, 2])
    empty_at_module["a"] = 1
    print("star containers:", xs, len(seen), empty_at_module)
    view = Span[int32](xs)
    view[0] = 6
    print("star Span:", xs)
    p = Ptr[int32]()
    print("star Ptr:", not p)
    # A user's generic with an integer parameter, and a static method of it.
    print("star user generic:", Buf[int32, 4](7).items, Maker[int32].doubled(3))
    # A value is indexed.
    print("star values:", fns[0](5), cells[0].bump(), named["int"].bump())
    print("star values changed:", cells[0].n, named["int"].n)
    # Both copies of a handler's body construct.
    for bad in [True, False]:
        try:
            if bad:
                raise ValueError("v")
            raise KeyError("k")
        except (ValueError, KeyError):
            print("star handler:", len(Array[int32, 2]()))
