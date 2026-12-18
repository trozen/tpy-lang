# The value-union tuple unpack in a method and a closure.
from tpy import int32, int64


class C:
    # method: an unpack of a parameter list element
    def m(self, ts: list[tuple[int32 | int64, int32]]) -> None:
        x, n = ts[0]  # tpyc: ok
        print("method", isinstance(x, int64), n)


# closure: an unpack of a captured list element
def closure(ts: list[tuple[int32 | int64, int32]]) -> None:
    def inner() -> None:
        x, n = ts[1]  # tpyc: ok
        print("closure", isinstance(x, int64), n)
    inner()


def main() -> None:
    ts: list[tuple[int32 | int64, int32]] = [(int64(5), 1), (int32(2), 2)]
    C().m(ts)
    closure(ts)
