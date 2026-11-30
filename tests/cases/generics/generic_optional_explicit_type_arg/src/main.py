# A generic `-> T | None` called with an explicit type argument, passed on to a
# `T | None` parameter, and None at a parameter whose T is explicit.
from tpy import int32, readonly
import part_own


class C:
    def __init__(self, n: int32) -> None:
        self.n = n


def empty[T]() -> T | None:
    return None  # the trait form's empty value  # tpyc: ok


def is_def[T](o: T | None) -> bool:
    return o is not None


def show[T](o: T | None) -> None:
    if o is None:
        print("none")
    else:
        print("some", o)


def relay[T](x: T) -> None:
    show[T](None)  # None at the trait parameter, T fixed explicitly  # tpyc: ok


def main() -> None:
    e = empty[int32]()
    print("explicit result", is_def(e), is_def(empty[bool]()), is_def(empty[C]()))
    relay(3)
    relay(False)
    relay(C(2))  # the open-T None at a class T
    c = C(1)
    print("explicit", is_def[int32](None), is_def[C](c))
    # an explicit `readonly` value argument stores as its plain form: None is
    # the twin's `std::nullopt`, beside a non-None call
    print("explicit ro", is_def[readonly[int32]](None),  # tpyc: ok
          is_def[readonly[bool]](None), is_def[readonly[int32]](4))
    # ... and at a class: the twin's `const C*`, null for None
    print("explicit ro class", is_def[readonly[C]](None),  # tpyc: ok
          is_def[readonly[C]](c))
    part_own.main()


main()
