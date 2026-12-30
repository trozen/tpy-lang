# A list bound to a name holds `int32 | None` already, so it is not passed as a
# list of `int64 | None`; the same list written in the call converts.
from tpy import int32, int64


def count(v: list[int64 | None]) -> None:
    print(len(v))


def f(p: int32 | None) -> None:
    count([p])
    xs = [p]
    count(xs)  # tpyc: error(/Type mismatch in argument 'v': expected int64 \| None, got int32 \| None/)


def main() -> None:
    f(7)


main()
