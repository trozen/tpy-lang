# Reading one element of a tuple holding a value union is refused, where its
# unpack twin `x, _ = t` compiles (BUGS.md#value-union-tuple-element-reads-reject).
from tpy import int32, int64


def elem_read() -> None:
    t: tuple[int32 | int64, int32] = (int64(5), 1)
    x = t[0]  # tpyc: error(/not yet supported/)
    print("elem_read", isinstance(x, int64))


def main() -> None:
    elem_read()


main()
